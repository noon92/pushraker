# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Apprise's services, loaded as they're used.

Apprise loads every one of its services (over 200: MQTT, Twitter, Matrix
and their libraries) the first time any is asked for: about 20 MB, on a
printer inside Moonraker, for the two or three a user sends to. Here a
service is loaded when its kind of address (ntfys://, tgram://) is first
looked up, and only that one.

How (Apprise 1.8 and later, whose manager loads on demand; older ones
load everything when imported, and nothing changes there):

- install() marks Apprise's manager as loaded with nothing in it, and
  puts stand-ins in place of its two tables (by address kind, by
  service);
- an address kind not in the table yet is looked up in a list read from
  Apprise's own source files (protocol = "..."), and that service's file
  loaded, through the manager's own load_modules;
- anything else falls back to what Apprise does today, loading them
  all: a kind the list doesn't know (https://, a typo), or anything
  that walks the whole table (Apprise's own list of services).

So what any caller in the process sees (Moonraker's own [notifier] too)
is what it sees today; only when a service is loaded changes. Any
failure here: everything is loaded, as before.

PUSHRAKER_APPRISE_ALL=1 turns this off."""

from __future__ import annotations

import functools
import logging
import os
import re
import tempfile
import threading
from typing import Any, Dict, Iterable, Optional
from urllib.parse import parse_qs, quote, urlsplit

log = logging.getLogger(__name__)

# Pushraker's own kinds (ntfy.py, discord.py, services.py, webhook.py), registered by Apprise's
# decorator, which first asks whether the kind is taken: not a reason to
# load everything
OWN = {"pntfy", "discordwh", "discorddm", "psvc", "pjson"}

_lock = threading.RLock()
_local = threading.local()
_mgr: Any = None
_installed = False
_full = False
# {address kind: the plugin file's name}, read once from Apprise's files
_index: Optional[Dict[str, str]] = None

_PROTO = re.compile(
    r"^\s+(?:secure_)?protocol\s*=\s*(\([^)]*\)|[\"'][^\"'\n]*[\"'])",
    re.M)
_QUOTED = re.compile(r"[\"']([a-z0-9_+.-]+)[\"']", re.I)
_FILE = re.compile(r"^(?P<name>(?!base|_)[a-z0-9_]+)(\.py)?$", re.I)


def _busy() -> bool:
    return bool(getattr(_local, "busy", 0))


class _Quiet:
    """While the manager itself fills its tables: the stand-ins act as
    plain dicts (this thread only)."""

    def __enter__(self) -> None:
        _local.busy = getattr(_local, "busy", 0) + 1

    def __exit__(self, *_a: Any) -> None:
        _local.busy -= 1


def _foreign() -> bool:
    """Someone else is in the manager's own loader right now (its lock
    is held, and not by a load of ours: those run under _lock and
    _Quiet). Possibly this very thread, asking from inside it: loading
    here would wait for that lock forever. The table as it is, then."""
    try:
        return bool(_mgr._lock.locked())
    except AttributeError:
        return False


def index() -> Dict[str, str]:
    """{address kind: plugin file name}, from Apprise's plugin files'
    own text (nothing is imported)."""
    global _index
    if _index is not None:
        return _index
    out: Dict[str, str] = {}
    folder = _mgr.module_path
    for entry in sorted(os.listdir(folder)):
        m = _FILE.match(entry)
        if not m:
            continue
        path = os.path.join(folder, entry)
        files = [path]
        if os.path.isdir(path):
            # A service in a folder of its own (email/)
            files = [os.path.join(path, f) for f in sorted(os.listdir(path))
                     if f.endswith(".py")]
        elif not entry.endswith(".py"):
            continue
        for fp in files:
            try:
                with open(fp, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            for found in _PROTO.finditer(text):
                for kind in _QUOTED.findall(found.group(1)):
                    out.setdefault(kind.lower(), m.group("name"))
    _index = out
    return out


def _temp() -> Any:
    """Where: in memory when the disk is almost full (without its service
    a notification can't go out)."""
    from . import diskroom
    try:
        return diskroom.temp_dir()
    except OSError:
        return None


def _load(names: Iterable[str]) -> None:
    """These plugin files, through the manager's own loader (it loads
    what a folder lists: a folder listing only these)."""
    names = [n for n in names if n not in dict.keys(_mgr._module_map)]
    if not names:
        return
    with tempfile.TemporaryDirectory(prefix="pushraker-apprise-",
                                     dir=_temp()) as d:
        for n in names:
            open(os.path.join(d, n + ".py"), "w").close()
        with _Quiet():
            _mgr.load_modules(path=d)


def full() -> None:
    """Every service, as Apprise does itself."""
    global _full
    with _lock:
        if _full or _mgr is None or _foreign():
            return
        _full = True
        logger = logging.getLogger("apprise")
        was = logger.level
        # (the ones already loaded are each reported as a warning)
        logger.setLevel(logging.ERROR)
        try:
            with _Quiet():
                _mgr.load_modules()
        finally:
            logger.setLevel(was)


def _want(kind: Any) -> None:
    """An address kind that isn't in the table: its service loaded, or
    all of them."""
    if _full or _busy() or not isinstance(kind, str):
        return
    with _lock:
        if _full or dict.__contains__(_mgr._schema_map, kind):
            return
        if kind in OWN or _foreign():
            return
        try:
            name = index().get(kind.lower())
            if name:
                _load([name])
        except Exception:
            log.exception("[pushraker] apprise: loading %s", kind)
            name = None
        if not dict.__contains__(_mgr._schema_map, kind):
            full()


class _Kinds(dict):
    """Apprise's table by address kind: a kind it lacks is loaded when
    asked for."""

    def __contains__(self, kind: Any) -> bool:
        if not dict.__contains__(self, kind):
            _want(kind)
        return dict.__contains__(self, kind)

    def __missing__(self, kind: Any) -> Any:
        _want(kind)
        if dict.__contains__(self, kind):
            return dict.__getitem__(self, kind)
        raise KeyError(kind)

    def get(self, kind: Any, default: Any = None) -> Any:
        return self[kind] if kind in self else default

    def _all(self) -> None:
        if not _busy():
            full()

    def __iter__(self) -> Any:
        self._all()
        return dict.__iter__(self)

    def keys(self) -> Any:
        self._all()
        return dict.keys(self)

    def values(self) -> Any:
        self._all()
        return dict.values(self)

    def items(self) -> Any:
        self._all()
        return dict.items(self)

    def __len__(self) -> int:
        self._all()
        return dict.__len__(self)


class _Services(dict):
    """Apprise's table by service: walking it loads them all (Apprise's
    own list of services, a web address tried against each)."""

    def _all(self) -> None:
        if not _busy():
            full()

    def __iter__(self) -> Any:
        self._all()
        return dict.__iter__(self)

    def keys(self) -> Any:
        self._all()
        return dict.keys(self)

    def values(self) -> Any:
        self._all()
        return dict.values(self)

    def items(self) -> Any:
        self._all()
        return dict.items(self)

    def __len__(self) -> int:
        self._all()
        return dict.__len__(self)


def install() -> bool:
    """Once, before anything asks Apprise for a service. True: services
    load as they're used; False: as Apprise does (already loaded, an
    older Apprise, switched off, or anything unexpected)."""
    global _mgr, _installed
    with _lock:
        if _installed:
            return True
        if os.environ.get("PUSHRAKER_APPRISE_ALL") == "1":
            return False
        try:
            from apprise.manager_plugins import NotificationManager
            mgr = NotificationManager()
            if bool(mgr) or getattr(mgr, "_module_map", 1) is not None \
                    or not os.path.isdir(mgr.module_path) \
                    or not hasattr(mgr, "_schema_map") \
                    or not hasattr(mgr, "_loaded"):
                # Loaded already (Moonraker's [notifier] came first), or
                # not the manager this was written for
                return False
            _mgr = mgr
            with tempfile.TemporaryDirectory(
                    prefix="pushraker-apprise-", dir=_temp()) as d:
                # Nothing listed: the manager counts as loaded, empty
                with _Quiet():
                    mgr.load_modules(path=d)
            if not bool(mgr) or type(mgr._schema_map) is not dict \
                    or type(mgr._module_map) is not dict:
                raise RuntimeError("manager not as expected")
            mgr._schema_map = _Kinds(mgr._schema_map)
            mgr._module_map = _Services(mgr._module_map)
            _installed = True
            return True
        except Exception as e:
            log.info("[pushraker] apprise: every service loaded (%s)", e)
            _mgr = None
            return False


def need(urls: Iterable[str]) -> None:
    """These addresses' services, loaded now (a slow step, a file each:
    off the event loop), so a send doesn't wait for one."""
    if not _installed or _full:
        return
    for url in urls:
        kind = str(url or "").strip().partition("://")[0].lower()
        if kind and kind not in OWN:
            _want(kind)


def _table() -> Any:
    """The installed Apprise's table by address kind, whichever version
    it is (from 1.7 on a manager, before that a plain dict)."""
    if _mgr is not None:
        return _mgr._schema_map
    import importlib
    for where, name in (("apprise.plugins", "N_MGR"),
                        ("apprise.manager_plugins", "NotificationManager"),
                        ("apprise.common", "NOTIFY_SCHEMA_MAP")):
        try:
            got = getattr(importlib.import_module(where), name)
        except (ImportError, AttributeError):
            continue
        return got() if isinstance(got, type) else got
    return {}


def has(kind: str) -> bool:
    """Whether the installed Apprise has a service for this kind of
    address. Nothing is loaded for it (where services load one by one):
    a typo must not load them all."""
    if _installed and not _full:
        return dict.__contains__(_mgr._schema_map, kind) or kind in index()
    return kind in _table()


def service(kind: str) -> Any:
    """The installed Apprise's class for this kind of address, loaded."""
    return _table()[kind]


# At the end of an "Other" destination's address (services.MARK)
OTHERS = "prkr=other"


@functools.lru_cache(maxsize=32)
def _provider(domain: str) -> str:
    """The server Apprise uses for a mail provider's domain entered in its
    place (gmx.de: mail.gmx.com); "": it has none for it."""
    import importlib
    for where in ("apprise.plugins.email.templates",
                  "apprise.plugins.NotifyEmail"):
        try:
            rows = importlib.import_module(where).EMAIL_TEMPLATES
        except (ImportError, AttributeError):
            continue
        for _name, rx, what in rows:
            if rx.match("x@" + domain):
                return str(what.get("smtp_host") or "").lower()
    return ""


@functools.lru_cache(maxsize=64)
def mail_server_read(host: str, user: str) -> bool:
    """Whether Apprise reads this email server as the one entered."""
    url = (f"mailtos://{quote(user or 'x', safe='')}:x@{host}:587"
           "?from=x%40x.example&to=x%40x.example")
    try:
        import apprise
        ap = apprise.Apprise()
        return bool(ap.add(url)) and not astray(url, ap) and all(
            getattr(x, "smtp_host", True) for x in ap)
    except Exception:
        return True             # (not a reason to stop it)


def astray(url: str, services: Any) -> bool:
    """Whether Apprise would send this somewhere else than the address says:
    it takes a server's name it can't read for something else (ntfy.sh's
    topics, the server of an email login). The last word on it, whatever the
    checks of what was typed let through."""
    kind, _, rest = url.partition("://")
    kind = kind.lower()
    if kind not in ("ntfy", "ntfys", "gotify", "gotifys", "json", "jsons",
                    "mailto", "mailtos"):
        return False
    try:
        parts = urlsplit("x://" + rest)
        want = (parts.hostname or "").rstrip(".").lower()
    except ValueError:
        return True
    if url.endswith(OTHERS):
        # Apprise's own address: a name in the server's place can be meant
        # as something else there (ntfy://topic, an email domain with smtp=)
        q = parse_qs(parts.query)
        if "smtp" in q if kind.startswith("mailto") else (
                kind.startswith("ntfy") and (
                    "mode" in q or not parts.path.strip("/")
                    or not ("@" in parts.netloc or "token" in q))):
            return False
    for service in services:
        got = getattr(service, "smtp_host" if kind.startswith("mailto")
                      else "host", ...)
        if got is ...:
            continue            # (it doesn't say: no reason to stop it)
        if not got and not kind.startswith("mailto"):
            # (ntfy: its public server)
            if want in ("ntfy.sh", "www.ntfy.sh"):
                continue
            return True
        got = str(got or "").strip("[]").rstrip(".").lower()
        if got and got != want and not (
                kind.startswith("mailto") and _provider(want) == got):
            return True
    return False


def threads(most: int) -> None:
    """Standalone, in its event loop: as many threads as this for sending,
    every printer together. (Apprise has six to eight, in pools of its own
    or, in older versions, the loop's: one server that takes messages and
    says nothing held up every printer's faults at all the others.)"""
    import asyncio
    from concurrent.futures import ThreadPoolExecutor
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(most))
    try:
        import apprise.apprise as made
    except ImportError:
        return
    for name in ("_shared_executor", "_coordinator_executor"):
        if getattr(made, name, 0) is None:
            setattr(made, name, ThreadPoolExecutor(most))


def usable(kind: str) -> bool:
    """False: its service needs a library that isn't installed."""
    try:
        return bool(getattr(_table()[kind], "enabled", True))
    except Exception:
        return True


def state() -> Dict[str, Any]:
    """For diagnostics: whether this is on, and what's loaded."""
    if not _installed:
        return {"on": False}
    return {"on": True, "all": _full,
            "loaded": sorted(dict.keys(_mgr._module_map))}
