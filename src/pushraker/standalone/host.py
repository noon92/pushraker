# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The standalone web server: port 4665 by default ("HONK" on a phone
keypad).

  /                       the printers: add, remove, the Klipper macros,
                          the password
  /p/<id>/                a printer's settings page (the same page as on
                          the printer)
  /p/<id>/server/pushraker/...   its API, and its incoming webhooks
  /login, /logout

Everything is behind the optional password except the incoming webhooks,
which have their own keys. The settings, one folder per printer, are under
the data folder (--data, /data in Docker): standalone.json (the printers,
their API keys, the password's hash: kept private, mode 600),
printers/<id>/config/pushraker.conf and its secrets, extensions/ (the
harnesses and plugins, shared).
"""

from __future__ import annotations

import asyncio
import collections
import configparser
import contextlib
import datetime
import errno
import hashlib
from html import escape as html_escape
import hmac
import ipaddress
import json
import logging
import os
import re
import urllib.parse
import secrets
import shutil
import socket
import sys
import tempfile
import threading
import time
import unicodedata
import zlib
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

from .. import __version__, extensions, history, lowprio, macros, selfupdate
from .. import debuglog, diagsend, i18n, livepage, old_defaults, resources
from .. import addresses, diskroom, door, sending, webclient, wholefile
from .. import within
from .. import obico as obicomod
from .. import scrub as scrubmod
from . import tailscale
from ..discover import netloc
from ..extensions import download_size, harness_line, is_connector
from .. import settings as cfgmod
from . import earlier, hostlog, scan
from . import webserver as web
from .identity import Identity

# How pushraker reaches a printer from here is a harness of its own (a
# connector: harnesses/moonraker/), downloaded when the first printer
# that uses it is added and removed with the last (docs/design.md)
# Removing a printer: at most this long taking pushraker's things off it
# (without the page's steps)
UNHOOK_TIMEOUT = 15.
# ...and with them: the check, and each thing taken off
STEP_TIMEOUT = 20.
# After an update: how often to look whether a printer still prints
RESTART_POLL = 5.
# After start: when an update that was taken back is said
TAKEN_BACK_AFTER = 15.
# A printer's own plugin endpoint (/p/<id>/server/pushraker/extensions):
# what only looks, or sets what waits for no print. Everything else there
# is a plugin change, refused while any printer prints
PLUGIN_LOOKS = ("", "banner", "ready", "check", "versions", "auto", "link",
                "option")
CONNECTOR = "moonraker"
# The other connectors, by their id (a printer's "kind" as the page sends
# it), and their makers' names. Each runs on the Moonraker one, which is
# kept while any of them has a printer
OTHER_CONNECTORS = {"bambu": "Bambu Lab", "elegoo": "Elegoo",
                    "anycubic": "Anycubic", "marlin": "Marlin",
                    "prusa": "Prusa"}


def connector(name: str = CONNECTOR) -> Any:
    """The connector's module, downloaded first when it isn't
    here yet (blocking: call it from a worker thread). Raises when it
    can't be had."""
    reg = extensions.REGISTRY
    if not reg.installed(name):
        lines: List[str] = []
        reg.install(name, lines)
    elif reg.stale(name):
        # An older version: the newer one, or on with what's here
        try:
            reg.install(name, [])
        except Exception as e:
            logging.info("[pushraker] %s: an earlier version used (%s)",
                         name, i18n.in_english(e))
    # What it needs off the printer (the Bambu connector's MQTT library)
    reg.requirements_for(name, [])
    mod = reg.module(name)
    if mod is None:
        raise RuntimeError(i18n.t(
            "srv.host.connector.failed", name=name,
            error=reg._failed.get(name) or i18n.t("srv.host.connector.log")))
    return mod


log = logging.getLogger(__name__)

PORT = 4665
# Seconds from being told to stop until it has, at most
STOP_WITHIN = 7.5
# The oldest Tornado standalone is made for (pyproject.toml)
TORNADO = (6, 6, 2) if sys.version_info >= (3, 11) else (6, 5, 10)
CONFIG = "standalone.json"     # Pushraker's own record (printers, password)
# The settings a person edits by hand: the same name as on a printer
HAND_CONF = "pushraker.conf"
HAND_CONF_TEXT = """\
# Pushraker's own settings, for every printer (each printer's are in
# printers/<id>/config/pushraker.conf). Read when they're used: no restart.
[pushraker]
format: 3
# Seconds before a confirmation's red button works (Reset, Remove,
# Restore, Discard changes); 0: no countdown. Without the # before it, the
# number written here is used; with it, Pushraker's default
# countdown: 3
# Names besides the local ones that may open Pushraker (a reverse
# proxy's), comma-separated
allowed_hosts:
# A reverse proxy's IP address (or network), comma-separated: wrong
# passwords are then counted for each visitor, not for the proxy
trusted_proxies:
"""
COOKIE = "pushraker_session"
SESSION_DAYS = 30
PBKDF2_ROUNDS = 200_000
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
MACRO_FILE = macros.MACRO_FILE
INCLUDE = macros.INCLUDE
PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The macros themselves: pushraker.macros (the same on the printer)
MACRO_OBJECT = macros.MACRO_OBJECT
macro_version = macros.macro_version
_body = macros._body
# Open without the password: the incoming webhooks (they check their own
# key), the login page, and a notification's Mute this print and
# Stop reminding buttons: their pages and the pages' button (the key of
# what they are about is in the link; without it the page says nothing and
# the button does nothing)
OPEN = re.compile(r"^/(login|p/[^/]+/server/pushraker/"
                  r"(hook|mute_print|stop_reminding|"
                  r"mute_press))$")
HOOK = re.compile(r"^/p/[^/]+/server/pushraker/hook$")
# The camera bridge's page and what it shows
LIVE = re.compile(r"^/p/[^/]+/live(\.[a-z0-9]+)?$")
# Where to go after logging in: this host's own pages only
# (and the Diagnostics ready link's file, opened from a phone)
NEXT_RE = re.compile(r"^/(p/[a-z0-9_-]+(/|/live)?|"
                     r"api/diagnostics/file/[\w.-]+)?$")
# Links with a key of their own: open under any name
ANY_NAME = re.compile(r"^/p/[^/]+/server/pushraker/"
                      r"(hook|mute_print|stop_reminding|mute_press)$")
LOGIN_TRIES = 5            # wrong passwords in a row before logins slow
LOGIN_SLOW_MAX = 5.0       # the longest a login is held back, seconds
# Passwords checked at once, every address's together (each check is a
# slow hash: many addresses can't keep every core busy); the others wait
# their turn, and past LOGIN_CHECKS_QUEUE waiting more are refused
LOGIN_CHECKS_MAX = 2
LOGIN_CHECKS_QUEUE = 32
# Wrong passwords remembered for the hourly count (the oldest go first)
LOGIN_WRONG_KEPT = 10000
# Wrong passwords, every address's together: more than LOGIN_ALERT within
# LOGIN_ALERT_WINDOW send a Pushraker error, at most LOGIN_ALERT_PER_HOUR
# an hour (LOGIN_ALERT_GAP apart), with how many there were in the past
# hour
LOGIN_ALERT = 3
LOGIN_ALERT_WINDOW = 180.
LOGIN_ALERT_PER_HOUR = 3
LOGIN_ALERT_GAP = 3600. / LOGIN_ALERT_PER_HOUR
HOOK_KEYLESS_BODY = 64 * 1024  # a webhook body read before its key is known
HOOK_BODY = 3 * 1024 * 1024    # ...and with its key: a picture as base64 and
                               # the text (component.API_PICTURE_MAX,
                               # HOOK_TEXT_MAX), with room to spare
SENDING_THREADS = 32       # for every printer together
OPEN_BODY = 16 * 1024      # what anybody may send without the password: the
                           # login's form, a link's key. (800 KB of small
                           # form fields took the loop a minute to read)
LOGIN_QUEUE_MAX = 30.0     # an address's logins already waiting this long:
                           # refuse more from it
LOGIN_ADDRESSES = 4096     # addresses remembered at most (the oldest go)


def login_source(addr: str) -> str:
    """Whose logins are counted together: an IPv4 address, or an IPv6
    address's /64 (one home network: many addresses don't each get their
    own tries)."""
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return addr
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        if not ip.is_loopback:
            return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


def visitor(remote: str, forwarded: str, proxies: str) -> str:
    """Who sent a request: its own address, or, from a proxy the owner
    trusts (pushraker.conf's trusted_proxies), the one that proxy says it
    was sent from: the last in X-Forwarded-For that isn't a trusted
    proxy's too (what is before it, anybody can write)."""
    nets = []
    for p in re.split(r"[,\s]+", proxies):
        try:
            nets.append(ipaddress.ip_network(p, strict=False))
        except ValueError:
            pass

    def address(text: str) -> Any:
        try:
            ip = ipaddress.ip_address(text.strip().strip("[]"))
        except ValueError:
            return None
        return getattr(ip, "ipv4_mapped", None) or ip
    who = remote
    for before in reversed(forwarded.split(",")):
        ip = address(who)
        if ip is None or not any(ip in n for n in nets) or \
                address(before) is None:
            break
        who = str(address(before))
    return who


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:32]
    return s or "printer"


def hash_password(password: str, salt: Optional[str] = None) -> Dict[str, str]:
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt),
                            PBKDF2_ROUNDS).hex()
    return {"salt": salt, "hash": h}



def _left_name(what: str) -> str:
    """Something pushraker added to a printer, by its id (added_to), as
    the list of what's left there says it."""
    if what == "macros":
        return i18n.t("srv.host.left.macros")
    if what == "sidebar":
        return i18n.t("srv.host.left.sidebar")
    return i18n.t("srv.host.left.helixscreen")


class _Stopped(Exception):
    """A download cancelled while its log was being written."""


class Request(door.Inside):
    """Moonraker's WebRequest, for the component's endpoints."""

    def __init__(self, action: str, args: Dict[str, Any]) -> None:
        self.action = action
        self.args = args

    def get_action(self) -> str:
        return self.action

    def get_args(self) -> Dict[str, Any]:
        return self.args


RX_HOSTNAME = re.compile(r"[A-Za-z0-9]([A-Za-z0-9\-]{0,61}[A-Za-z0-9])?"
                         r"(\.[A-Za-z0-9]([A-Za-z0-9\-]{0,61}[A-Za-z0-9])?)*")


def address_error(addr: str) -> str:
    """Why this isn't a pushraker address (a host name or IP address, no
    port, scheme or path), or ""."""
    if not addr:
        return ""
    if "://" in addr or "/" in addr:
        return i18n.t("srv.host.address.only")
    if addr.startswith("["):
        return "" if addr.endswith("]") and _ip(addr[1:-1]) else \
            i18n.t("srv.host.address.port")
    if ":" in addr:
        return "" if _ip(addr) and addr.count(":") > 1 else \
            i18n.t("srv.host.address.port")
    if _ip(addr) or RX_HOSTNAME.fullmatch(addr):
        return ""
    return i18n.t("srv.host.address.bad")


def browser_port(host_header: str) -> int:
    """The port in a Host header; 0 when it names none."""
    h = host_header.strip()
    tail = h.rsplit("]", 1)[1] if h.startswith("[") else (
        h if h.count(":") == 1 else "")
    if ":" in tail:
        try:
            return int(tail.rsplit(":", 1)[1])
        except ValueError:
            return 0
    return 0


def browser_host(host_header: str) -> str:
    """The address in a Host header, without its port; "" for a loopback
    or anything that isn't an address."""
    h = host_header.strip()
    if h.startswith("["):
        h = h[1:h.find("]")] if "]" in h else ""
    elif h.count(":") == 1:
        h = h.split(":", 1)[0]
    if not h or h == "localhost" or address_error(h):
        return ""
    try:
        if ipaddress.ip_address(h).is_loopback:
            return ""
    except ValueError:
        pass
    return h

def _ip(s: str) -> bool:
    try:
        ipaddress.ip_address(s)
        return True
    except ValueError:
        return False


class Printer:
    """One printer: its Moonraker client, the stand-in server, its
    component."""

    def __init__(self, host: "Host", conf: Dict[str, Any]) -> None:
        self.host = host
        self.conf = conf
        self.id = conf["id"]
        kind = str(conf.get("connector") or conf.get("connection")
                   or CONNECTOR)
        # (on the event loop: the one that is here, also an earlier
        # version. A newer one is ensure_connector's to download)
        mr = extensions.REGISTRY.module(kind) or connector(kind)
        self.client = mr.MoonrakerClient(
            conf["url"], conf.get("api_key", ""), host.session,
            conf.get("username", ""), conf.get("password", ""),
            agent=host.agent())
        # Whether what answers at its address is this printer
        self.identity = Identity(
            conf, lambda: [c for c in host.conf["printers"]
                           if c.get("id") != self.id],
            host.save, self._tell_other)
        self.client.identity = self.identity
        self._download = getattr(self.client, "download", None)
        if self._download is not None:
            self.client.download = self._roomy_download
        data = os.path.join(host.data_dir, "printers", self.id)
        os.makedirs(os.path.join(data, "config"), exist_ok=True)
        if hasattr(self.client, "cache"):
            # A connector's own files (Bambu: the job's 3MF)
            self.client.cache = os.path.join(data, "connector")
        self.shim = mr.Shim(self.id, self.client, data, {
            "pushraker_extensions": os.path.join(host.data_dir,
                                                 "extensions"),
            # Where notifications go: shared by every printer
            "pushraker_destinations": host.data_dir,
            # A harness chosen when the printer was added (its model
            # wasn't recognised); "" = by what it reports
            "pushraker_harness": conf.get("harness", ""),
            "pushraker_detected": conf.get("detected", "")})
        from ..component import PushNotifications
        self.component = PushNotifications(mr.Config(self.shim, {
            # (one added before names were checked can have any length)
            "name": cfgmod.clean_name(conf.get("name")) or self.id}))

    async def _roomy_download(self, path: str, dest: str, *a: Any,
                              **kw: Any) -> bool:
        """The connector's download, but for a file that this computer's
        disk has no room for (diskroom.py): then it is as if the printer
        hadn't given it, and what is read from it is left out."""
        folder = os.path.dirname(dest)
        sp = diskroom.space(folder)
        if sp is not None:
            name = urllib.parse.unquote(path.split("/gcodes/", 1)[-1])
            files = getattr(getattr(self, "shim", None), "files", None)
            try:
                size = int((files.meta.get(name) or {}).get("size") or 0)
            except (AttributeError, TypeError, ValueError):
                size = 0
            if diskroom.low(folder) or \
                    sp.free - size < diskroom.limit(sp.total):
                return False
        return await self._download(path, dest, *a, **kw)

    def drop_copies(self) -> int:
        """The copies of printed G-code files kept here deleted, but for
        the one being printed: the printer has them. Bytes freed."""
        files = getattr(self.shim, "files", None)
        if files is None or files.on_printer:
            return 0
        keep = files.local(self.component._job_filename or "") \
            if getattr(self.component, "_job_active", False) else None
        freed = 0
        for folder, _d, names in os.walk(files.gcodes):
            if ".thumbs" in folder.split(os.sep):
                continue        # (small, and this print's may be there)
            for n in names:
                p = os.path.join(folder, n)
                if n.endswith(".part") or os.path.realpath(p) == keep:
                    continue
                try:
                    size = os.path.getsize(p)
                    os.remove(p)
                    freed += size
                except OSError:
                    pass
        return freed

    def _tell_other(self, why: str) -> bool:
        """Another printer answers at its address: said once. False while
        its notifications can't be sent yet."""
        comp = getattr(self, "component", None)
        if comp is None or "pushraker_error" not in (comp.rows or {}):
            return False
        comp._pushraker_error(i18n.t("srv.host.other.what"), why,
                              key=f"other:{self.id}", mine=True)
        return True

    def other(self) -> bool:
        """Not connected because another printer answers there."""
        return self.identity.other is not None and \
            not self.client.connected.is_set() and \
            self.client.last_error == self.identity.why

    def display_name(self) -> str:
        """The name the user gave it: its Printer name setting once its
        settings are loaded (renamed on its General tab), else the name it
        was added with."""
        s = getattr(self.component, "settings", None) or {}
        return str(s.get("name") or self.conf.get("renamed")
                   or self.conf.get("name") or self.id)

    def keep_name(self) -> None:
        """Renamed: known by that name too while its settings aren't read
        (after a restart, until it answers or its page is opened)."""
        name = str((self.component.settings or {}).get("name") or "")
        if name and name != (self.conf.get("renamed")
                             or self.conf.get("name")):
            self.conf["renamed"] = name
            self.host.save()

    def start(self) -> None:
        # Its connection's tasks (and so its notifications) log as it
        hostlog.PRINTER.set(self.display_name())
        try:
            self.client.start()
            # (its settings now, whether or not the printer answers)
            self.component.read_early()
            self.component.remind_restore()
        finally:
            hostlog.PRINTER.set("")

    async def close(self) -> None:
        try:
            await self.component.close()
        except Exception:
            pass
        self.shim.forget()
        await self.client.close()
        # (what came in while its connection ended: nobody else ends it)
        for task in list(self.component._tasks):
            task.cancel()

    def summary(self) -> Dict[str, Any]:
        st = self.shim.conn.state.name.lower()
        key = str(getattr(self.component.printer, "key", "generic"))
        if key != "generic" and self.conf.get("detected") != key:
            # Kept, so removing it while it's offline still knows
            self.conf["detected"] = key
            self.host.save()
        self.keep_name()
        return {"id": self.id, "name": self.display_name(),
                "url": self.conf["url"],
                "login": bool(self.conf.get("api_key")
                              or self.conf.get("username")),
                "connected": self.client.connected.is_set(),
                # Its notifications switched on (Settings › General)
                "enabled": bool((self.component.settings or {}).get(
                    "enabled")),
                "klipper": st, "error": self.client.last_error,
                # Another printer answers at its address
                "other": self.other(),
                # When it stopped answering (Unix time; None: it answers,
                # or it hasn't answered since pushraker started)
                "offline_since": getattr(self.shim, "_lost_at", None),
                "harness": self.harness(), "model": self.model(),
                "harness_name": self.harness_name(),
                "connector": self.connector_name(),
                # (the connector's id: which kind of printer it is)
                "kind": str(self.conf.get("connector") or CONNECTOR)}

    def way(self) -> str:
        """How this printer is reached, where its kind has more than one
        way. Elegoo: "cc2" (a Centauri Carbon 2, with an access code) or
        "sdcp". "" for any other printer."""
        kind, url = self.conf.get("connector"), str(self.conf["url"])
        if kind == "elegoo":
            return "cc2" if url.startswith("elegoo2:") else "sdcp"
        return ""

    def login(self) -> str:
        """What this printer is logged in to with, for its General tab:
        "bambu" or "cc2" (an access code), "octoprint" or "key" (an API
        key), "prusa" (PrusaLink's password), "user" (a Moonraker user's
        password); "" where there is nothing of the kind. A Moonraker
        without one that asks for it now: "key"."""
        kind = str(self.conf.get("connector") or CONNECTOR)
        if kind in OTHER_CONNECTORS:
            return {"bambu": "bambu", "marlin": "octoprint",
                    "prusa": "prusa"}.get(kind) or (
                        "cc2" if self.way() == "cc2" else "")
        if self.conf.get("username"):
            return "user"
        return "key" if self.conf.get("api_key") or (
            not self.client.connected.is_set() and re.search(
                r"\b401\b|unauthori[sz]ed|wants a login", i18n.in_english(
                    self.client.last_error or ""), re.I)) else ""

    def harness_name(self) -> str:
        key = self.harness()
        return "" if key == "generic" else str(
            (extensions.REGISTRY.manifest(key) or {}).get("name") or key)

    def harness(self) -> str:
        """The printer's harness: as detected while connected, else the
        one chosen by hand or last detected (kept in its conf)."""
        key = str(getattr(self.component.printer, "key", "generic"))
        if key != "generic":
            return key
        return str(self.conf.get("harness") or self.conf.get("detected")
                   or "generic")

    def connector_name(self) -> str:
        """How pushraker talks to it (its connector), for the printers
        list: "Moonraker", "Bambu Lab"."""
        cid = str(self.conf.get("connector") or self.conf.get("connection")
                  or CONNECTOR)
        name = str((extensions.REGISTRY.manifest(cid) or {}).get("name")
                   or cid)
        return name

    def model(self) -> str:
        """The printer's model, as its harness knows it ("" when none)."""
        key = self.harness()
        if key == "generic":
            return ""
        model = str(getattr(self.component.printer, "model_name", "") or "")
        if model and model != "Creality printer":
            return model
        man = extensions.REGISTRY.manifest(key) or {}
        # (a connector alone, no harness: no model)
        return "" if man.get("connector") == key else str(
            man.get("name") or model)


class _HookLarge(Exception):
    """An incoming webhook's request over HOOK_BODY."""


class Host:
    def __init__(self, data_dir: str, port: Optional[int] = None) -> None:
        self.data_dir = os.path.abspath(data_dir)
        diskroom.home(self.data_dir)
        os.makedirs(self.data_dir, exist_ok=True)
        self.path = os.path.join(self.data_dir, CONFIG)
        self.conf = self._load()
        # This Pushraker's language, for every printer (Pushraker ›
        # General's list; i18n.py)
        i18n.set_language(self.conf.get("language"))
        self.hand_path = os.path.join(self.data_dir, HAND_CONF)
        self._hand: Tuple[float, Dict[str, str]] = (-1., {})
        if not os.path.exists(self.hand_path):
            try:
                with open(self.hand_path, "w", encoding="utf-8") as f:
                    f.write(HAND_CONF_TEXT)
            except OSError:
                pass
        # Where harnesses and plugins are downloaded: set now, so the very
        # first printer added (before any printer exists) has somewhere
        extensions.REGISTRY.configure(os.path.join(self.data_dir,
                                                   "extensions"))
        # Started with --port: that's the port, at every start. The page
        # shows it and can't change it (a port set there came back as
        # this one at the next start)
        self.port_fixed = bool(port)
        if port:
            self.conf["port"] = port
        self.session: Any = None
        self.printers: Dict[str, Printer] = {}
        hostlog.private = self._private_words
        # Long steps the page follows (adding a printer, a scan): id ->
        # {"lines", "done", "result", "error"}
        self.jobs: Dict[str, Dict[str, Any]] = {}
        # Each address's wrong passwords in a row: past LOGIN_TRIES its
        # logins wait, longer with each wrong one, until a right password
        # from it clears its count. One address never slows another.
        # {address: [wrong in a row, when its next login may be checked,
        # last seen]}
        self._logins: Dict[str, List[float]] = {}
        # Every wrong password in the past hour, every address's together
        # (the Pushraker error), and when that error last went out
        self._wrong_times: Any = collections.deque(maxlen=LOGIN_WRONG_KEPT)
        self._checking = 0      # passwords being checked or waiting
        self._check_turn: Optional[asyncio.Semaphore] = None
        self._wrong_told = 0.0
        # The web server, so the port can move while running (run() sets
        # them; tests leave them None)
        self.runner: Any = None
        self.site: Any = None
        self.bind = "0.0.0.0"
        self._streams: Set[Any] = set()     # (live cameras being watched)
        # Check for updates automatically (About), for every printer here
        selfupdate.load_auto(self.data_dir)
        # Notification history: how many every printer keeps
        history.uncapped()
        history.load_keep(self.data_dir)
        self._update_task: Any = None
        # Tailscale's site number: picked at random on the first start
        self.ts_site()

    # -- settings --

    def _load(self) -> Dict[str, Any]:
        try:
            # (utf-8-sig: saved by Notepad, it starts with a mark that
            # isn't damage)
            with open(self.path, encoding="utf-8-sig") as f:
                conf = json.load(f)
        except FileNotFoundError:
            conf = {}
        except ValueError as e:
            # Damaged (a power cut mid-write): the copy from before the
            # last save, rather than not starting at all
            try:
                with open(self.path + ".bak", encoding="utf-8") as f:
                    conf = json.load(f)
                log.error("[pushraker] %s is damaged (%s): started from "
                          "the copy before the last save", self.path, e)
            except (OSError, ValueError):
                raise SystemExit(f"{self.path}: {e}")
        if not isinstance(conf, dict):
            raise SystemExit(f"{self.path}: not Pushraker's settings")
        conf.setdefault("port", PORT)
        conf.setdefault("printers", [])
        conf.setdefault("password", None)
        conf.setdefault("secret", secrets.token_hex(32))
        u = conf.get("universal")
        if isinstance(u, dict) and isinstance(u.get("rows"), dict):
            # The System notifications: what was never changed is at
            # today's default (save)
            u["rows"] = cfgmod.follow_rows(u["rows"], self._dests())
        return conf

    def _dests(self) -> Optional[List[Dict[str, Any]]]:
        """The destinations every printer shares, None: not readable."""
        try:
            return cfgmod.DestinationStore(self.data_dir).load()
        except OSError:
            return None

    def hand(self) -> Dict[str, str]:
        """pushraker.conf's [pushraker] (the settings edited by hand), read
        again when the file changes."""
        try:
            mtime = os.path.getmtime(self.hand_path)
        except OSError:
            return {}
        if mtime != self._hand[0]:
            cp = configparser.ConfigParser(interpolation=None,
                                           inline_comment_prefixes=("#",))
            try:
                # (Windows' Notepad can put a mark at its start)
                cp.read(self.hand_path, encoding="utf-8-sig")
                sec = dict(cp["pushraker"]) if cp.has_section("pushraker") \
                    else {}
            except (configparser.Error, OSError, UnicodeDecodeError) as e:
                log.warning("[pushraker] %s: %s", self.hand_path, e)
                sec = {}
            self._hand = (mtime, sec)
        return self._hand[1]

    def countdown(self) -> int:
        """Seconds before a confirmation's red button works (Reset,
        Remove, Restore, Discard changes...): pushraker.conf's countdown
        (an older standalone.json's "countdown" too), 0 to 60; 0: no
        countdown. Not there (or the old default, from when that was
        written out): the default."""
        hand, default = self.hand(), cfgmod.defaults()["countdown"]
        v = hand.get("countdown") or self.conf.get("countdown", default)
        try:
            n = int(v)
        except (TypeError, ValueError):
            return default
        if n == old_defaults.COUNTDOWN and "format" not in hand:
            return default
        return min(max(n, 0), 60)

    def allowed_hosts(self) -> List[str]:
        """pushraker.conf's allowed_hosts (comma-separated), with an older
        standalone.json's."""
        typed = [h.strip().lower() for h in re.split(
            r"[,\s]+", self.hand().get("allowed_hosts") or "") if h.strip()]
        return typed + [str(h).lower() for h in
                        self.conf.get("allowed_hosts") or []]

    def save(self) -> None:
        conf = self.conf
        u = conf.get("universal")
        if isinstance(u, dict) and isinstance(u.get("rows"), dict):
            conf = dict(conf, universal=dict(
                u, rows=cfgmod.mark_rows(
                    u["rows"], self._dests())))
        text = json.dumps(conf, indent=1)
        wholefile.room_here(self.path, len(text))
        tmp = self.path + ".part"
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
                # On the disk before it takes the old file's place: a power
                # cut otherwise left an empty file on some file systems, and
                # Pushraker didn't start again
                cfgmod._to_disk(f)
            wholefile.whole_here(tmp, text.encode())
        except OSError:
            # (a full disk gets its room back)
            with contextlib.suppress(OSError):
                os.remove(tmp)
            raise
        # The last one that worked, to fall back on (_load)
        # (as private as the file itself: it holds the same keys)
        try:
            if os.path.getsize(self.path) > 2:
                bak = self.path + ".bak"
                with open(self.path, "rb") as src:
                    data = src.read()
                # A damaged file never takes the good copy's place: this
                # save stopped before its end (a second power cut) left
                # neither, and Pushraker didn't start again
                if not isinstance(json.loads(data.decode("utf-8-sig")),
                                  dict):
                    raise ValueError
                bfd = os.open(bak, os.O_WRONLY | os.O_CREAT | os.O_TRUNC,
                              0o600)
                with os.fdopen(bfd, "wb") as dst:
                    dst.write(data)
                os.chmod(bak, 0o600)
        except (OSError, ValueError):
            pass
        os.replace(tmp, self.path)

    # -- the password --

    def _token(self, expires: int) -> str:
        msg = str(expires).encode()
        sig = hmac.new(bytes.fromhex(self.conf["secret"]), msg,
                       hashlib.sha256).hexdigest()
        return f"{expires}.{sig}"

    def _valid(self, token: str) -> bool:
        try:
            exp, _sig = token.split(".", 1)
            return int(exp) > time.time() and hmac.compare_digest(
                token, self._token(int(exp)))
        except Exception:
            return False

    def authorised(self, request: web.Request) -> bool:
        if not self.conf.get("password"):
            return True
        return self._valid(request.cookies.get(COOKIE, ""))

    async def check_password(self, password: str) -> bool:
        pw = self.conf.get("password") or {}
        if not pw:
            return True
        got = (await asyncio.get_event_loop().run_in_executor(
            None, hash_password, password, pw["salt"]))["hash"]
        return hmac.compare_digest(got, pw["hash"])

    def _own_name(self, name: str) -> bool:
        """Whether the owner has saved this name (door.known_name):
        Pushraker's Address, allowed_hosts, or a printer's Remote access
        IP or hostname (one name can lead to several programs here)."""
        return door.among(name, [
            self.conf.get("address"), *self.allowed_hosts(),
            *((getattr(p.component, "settings", None) or {})
              .get("remote_host") for p in list(self.printers.values()))])

    def _unknown_name(self, request: web.Request) -> web.Response:
        """The answer to a request under a name that may be a website's:
        a page that says what to do, or the same for a program."""
        text = i18n.t("srv.host.door.host",
                      name=door.shown_name(request.headers))
        if request.path.startswith("/api/") or "/server/" in request.path:
            return web.json_response({"error": {"message": text}},
                                     status=door.UNKNOWN_NAME)
        # (in a container its own address is of no use to a browser)
        ip = "" if in_docker() else scan._own_address()
        port = int(self.conf.get("port") or PORT)
        return web.Response(
            text=door.unknown_page(
                text, f"http://{ip}:{port}{request.path}" if ip else ""),
            content_type="text/html", status=door.UNKNOWN_NAME)

    # -- printers --

    def _add(self, conf: Dict[str, Any]) -> Printer:
        p = Printer(self, conf)
        p.component.page_url = lambda pid=p.id: self.page_url(pid)
        # What pushraker adds to the printer from its page (HelixScreen's
        # plugin), kept in its records here
        p.component.on_added = lambda what, on, pp=p: self.record_added(
            pp, what, on)
        p.component.universal = lambda: self.conf.get("universal")
        p.component.set_universal = self.set_universal
        p.component.first_channels = self.first_channels
        p.component.zone_known = self.zone
        p.component.zone_saved = self.zone_saved
        p.component.dnd_zones = lambda: {
            q.id: q.component._local_now()
            for q in self.printers.values()}
        p.component.dnd_lit = lambda: [
            q.id for q in self.printers.values()
            if q.component.lights_pictures()]
        # Plugins turned off for this printer (Plugins › Settings)
        p.component.plugins_off = lambda pid=p.id: (
            self.conf.get("plugins_off") or {}).get(pid) or ()
        # (whose hardware is remembered: New supported hardware detected)
        p.component.printer_key = p.id
        p.component._obico.shown = p.display_name
        self.printers[p.id] = p
        p.start()
        # (what Obico sees of it, logged as this printer's too)
        hostlog.PRINTER.set(p.display_name())
        try:
            obicomod.LINK.attach(p.component._obico)
        finally:
            hostlog.PRINTER.set("")
        return p

    def zone(self) -> str:
        """The time zone of the browser Pushraker is used from, for a
        printer none was stored for ("": not known yet). At the first start
        with it: as the printer saved last has it."""
        if "browser_timezone" not in self.conf:
            found = []
            for c in self.conf["printers"]:
                path = os.path.join(self.data_dir, "printers", str(c["id"]),
                                    "config", cfgmod.CONF_NAME)
                try:
                    with open(path, encoding="utf-8") as f:
                        m = re.search(r"(?m)^browser_timezone:[ \t]*(\S+)",
                                      f.read())
                    if m and cfgmod.RX_TIMEZONE.fullmatch(m.group(1)):
                        found.append((os.path.getmtime(path), m.group(1)))
                except (OSError, ValueError):
                    continue
            # (written with whatever is saved next)
            self.conf["browser_timezone"] = max(found)[1] if found else ""
        return str(self.conf["browser_timezone"] or "")

    def zone_saved(self, zone: str) -> None:
        """A browser's time zone, from a printer's page saved, or from a
        page opened while none was known."""
        if not zone or zone == self.zone() or \
                not cfgmod.RX_TIMEZONE.fullmatch(zone):
            return
        self.conf["browser_timezone"] = zone
        try:
            self.save()
        except OSError as e:
            # (nobody asked for it)
            log.info("[pushraker] %s can't be written: %s", self.path, e)
        for p in list(self.printers.values()):
            p.component.zone_new()

    async def h_zone(self, request: web.Request) -> web.Response:
        """The time zone of the browser that opened a page, where none was
        known (GET /api/printers says so)."""
        zone = str((await request.json()).get("timezone") or "")
        if not self.zone():
            self.zone_saved(zone)
        return web.json_response({"timezone": self.zone()})

    def first_channels(self) -> Dict[str, Any]:
        """Each destination's topic or recipients for the first printer
        added that has one: what a reset gives Pushraker's own
        notifications, and what they are filled in with while empty."""
        out: Dict[str, Any] = {}
        for p in self.printers.values():
            comp = getattr(p, "component", None)
            for k, v in cfgmod.channels_of(
                    getattr(comp, "settings", None) or {}).items():
                out.setdefault(k, v)
        return out

    async def set_universal(self, u: Dict[str, Any]) -> None:
        """Pushraker's own notifications (Pushraker › General): one
        setting, kept here, applied to every printer's sends."""
        self.conf["universal"] = u
        self.save()
        for p in list(self.printers.values()):
            comp = getattr(p, "component", None)
            if comp is None or comp.store is None:
                continue
            try:
                await comp.take_universal(u)
            except Exception as e:
                log.info("[pushraker] %s: Pushraker's notifications not "
                         "applied: %s", p.display_name(), e)

    async def ensure_connector(self, say: Any = None,
                               name: str = CONNECTOR) -> None:
        """The connector here before a printer needs it (its
        download in a worker thread, never on the event loop)."""
        reg = extensions.REGISTRY
        if not reg.installed(name) and say:
            say(i18n.t("srv.host.add.connector",
                       name=OTHER_CONNECTORS.get(name, "Moonraker"),
                       size=download_size(name)))
        await asyncio.get_event_loop().run_in_executor(
            lowprio.POOL, connector, name)

    def _name_of(self, conf: Dict[str, Any]) -> str:
        """A saved printer's name, as renamed since it was added. One that
        couldn't start yet: the name it was added with."""
        p = self.printers.get(str(conf.get("id")))
        return p.display_name() if p is not None else \
            str(conf.get("name") or conf.get("id"))

    def name_taken(self, name: str, but: str = "") -> bool:
        """Whether a printer other than `but` (an id) has this name."""
        return any(cfgmod.same_name(self._name_of(c), name)
                   for c in self.conf["printers"] if c.get("id") != but)

    def _check_free(self, name: str, url: str) -> None:
        """ValueError when a printer was added at this address, or has this
        name (what names a printer, a backup say, would mean either)."""
        # One printer, once: not again at an address already added
        # (the same IP and port: Klipper instances on one machine differ
        # by port)
        def where(u: str) -> str:
            p = urllib.parse.urlsplit(u)
            return p.netloc.lower()
        # (the saved ones: one that couldn't start yet is saved, not
        # running, and is started later)
        same = next((c for c in self.conf["printers"]
                     if where(str(c.get("url") or "")) == where(url)), None)
        if same is not None:
            raise ValueError(i18n.t("srv.host.add.already",
                                    name=self._name_of(same)))
        if self.name_taken(name):
            raise ValueError(i18n.t("srv.host.name_taken", name=name))

    def _new_id(self, name: str, left: bool = True) -> str:
        """The id a printer added under this name gets: no other printer's,
        and (left) none that a removed printer's folder is still there
        for."""
        base = slug(name)
        pid, n = base, 2
        taken = set(self.printers) | {c.get("id")
                                      for c in self.conf["printers"]}
        while pid in taken or left and os.path.lexists(
                os.path.join(self.data_dir, "printers", pid)):
            pid, n = f"{base}-{n}", n + 1
        return pid

    async def _removal_finished(self, name: str) -> None:
        """What a removed printer left under the id this name gives, when
        its removal stopped halfway (the computer went off, a file couldn't
        be deleted): the next printer added under that name had its
        settings, its history and its Do not disturb. Deleted now; what
        can't be stays, and the new printer gets another id (_new_id)."""
        pid = self._new_id(name, left=False)
        folder = os.path.join(self.data_dir, "printers", pid)
        if not os.path.lexists(folder):
            return
        log.info("[pushraker] %s: what a removed printer left is deleted",
                 folder)
        loop = asyncio.get_event_loop()
        try:
            await loop.run_in_executor(
                lowprio.POOL, extensions.REGISTRY.hardware_new, pid, None)
            cfgmod.DestinationStore(self.data_dir).printer_gone(pid)
            await loop.run_in_executor(lowprio.POOL, macros.forget, pid)
        except Exception as e:
            log.info("[pushraker] %s: %s", folder, e)
        # (not one that another tab added under it meanwhile)
        if pid == self._new_id(name, left=False):
            shutil.rmtree(folder, ignore_errors=True)

    async def add_printer(self, name: str, url: str,
                          api_key: str = "", username: str = "",
                          password: str = "", harness: str = "",
                          kind: str = "") -> Printer:
        name = cfgmod.clean_name(name)
        url = url.strip().rstrip("/")
        if kind in ("bambu", "anycubic", "prusa"):
            url = kind + "://" + re.sub(r"^\w+://", "", url)
        elif kind == "elegoo" and re.match(r"^elegoo2?://[^\s/]+$", url):
            pass
        elif not re.match(r"^https?://[^\s/]+", url):
            url = "http://" + url
        if not name:
            raise ValueError(i18n.t("srv.host.add.name"))
        self._check_free(name, url)
        if harness and not extensions.REGISTRY.manifest(harness):
            raise ValueError(i18n.t("srv.host.add.no_harness",
                                    name=repr(harness)))
        await self.ensure_connector(name=kind or CONNECTOR)
        await self._removal_finished(name)
        # (again: another tab may have added it meanwhile. From here on
        # nothing is waited for until it's stored)
        self._check_free(name, url)
        pid = self._new_id(name)
        conf = {"id": pid, "name": name, "url": url,
                "api_key": api_key.strip()}
        if username or password:
            # Kept to log in again (standalone.json is private, mode 600)
            conf.update(username=username.strip(), password=password)
        if harness:
            conf["harness"] = harness
        if kind in OTHER_CONNECTORS:
            # (Bambu Lab, Elegoo: the serial number and the access code, as
            # the login; Anycubic: the serial number; Marlin: OctoPrint's
            # API key; Prusa: the serial number and PrusaLink's password)
            conf["connector"] = kind
        self.conf["printers"].append(conf)
        # A plugin installed before this printer was added isn't added to
        # it: it's offered for it (its hardware seen), or put on it from
        # the plugin's Settings (HelixScreen: by its own screen)
        here = [x["id"] for x in extensions.REGISTRY.overview(
                    [], on_printer=False)
                if x["kind"] == "plugin" and x["installed"]
                # (one for every printer, FFmpeg: never off for any)
                and not x["global"] and x["id"] != "helixscreen"]
        if here:
            off = dict(self.conf.get("plugins_off") or {})
            off[pid] = sorted(set(off.get(pid) or []) | set(here))
            self.conf["plugins_off"] = off
        self.save()
        return self._add(conf)

    def agent(self) -> str:
        """This install's name on every printer's Moonraker: pushraker-
        and six characters, made once and kept (standalone.json). Never
        plain "pushraker": that's the printer's own pushraker's."""
        name = str(self.conf.get("agent") or "")
        if not re.fullmatch(r"pushraker-[0-9a-f]{6}", name):
            name = "pushraker-" + secrets.token_hex(3)
            self.conf["agent"] = name
            try:
                self.save()
            except Exception:
                pass
        return name

    async def unhook(self, p: Printer) -> List[str]:
        """Everything pushraker put on a printer, taken off again (no
        orphans): the macros added from here, Mainsail's sidebar link,
        the HelixScreen screen plugin. Returns what couldn't be removed.
        A printer that isn't connected isn't tried (it may be gone for
        good), and the whole thing gives up after UNHOOK_TIMEOUT: removing
        a printer never waits on it."""
        every = ["macros", "sidebar", "helixscreen"]
        if not p.client.connected.is_set():
            # Left there: what Pushraker's own records say it added
            return [_left_name(x["id"]) for x in self.added_to(p)]
        done: List[str] = []
        try:
            left = await asyncio.wait_for(self._unhook(p, done),
                                          UNHOOK_TIMEOUT)
        except asyncio.TimeoutError:
            log.info("[pushraker] %s: not answering, removed without "
                     "taking off what pushraker added", p.conf.get("name"))
            return [_left_name(x) for x in every if x not in done]
        return [_left_name(x) for x in left]

    async def _unhook(self, p: Printer, done: List[str]) -> List[str]:
        left: List[str] = []
        try:
            st = await self.macro_status(p)
            if st["file"] and st["included"] and not st["elsewhere"]:
                await self.macro_remove(p)
        except Exception as e:
            log.info("[pushraker] %s: macros not removed: %s",
                     p.conf.get("name"), e)
            left.append("macros")
        done.append("macros")
        try:
            msg = await p.component._sidebar_remote(False)
            if "not changed" in i18n.in_english(msg or ""):
                left.append("sidebar")
        except Exception:
            left.append("sidebar")
        done.append("sidebar")
        try:
            folder = "config/helixscreen/plugins/pushraker"
            mark = await p.client.fetch_text(
                f"/server/files/{folder}/.installed-by-pushraker")
            # Only when this install put it there (another pushraker's
            # stays)
            if mark is not None and mark.split()[2:3] == [
                    getattr(p.client, "saved_agent", p.client.agent)]:
                await p.client.http_json(
                    "DELETE", f"/server/files/directory?path={folder}"
                    "&force=true")
        except Exception:
            left.append("helixscreen")
        return left

    async def remove_printer(self, pid: str, unhook: bool = True) -> str:
        # (not while a save is reconnecting it: that brought it back)
        async with self._printer_lock(pid):
            return await self._remove_printer(pid, unhook)

    async def _remove_printer(self, pid: str, unhook: bool = True) -> str:
        """A printer and its settings removed, with everything pushraker
        put on it (unhook); its harness too when no other printer uses it
        (the page said so first). Returns the harness removed, or ""."""
        p = self.printers.get(pid)
        if p is None:
            raise KeyError(pid)
        # (the page took them off step by step, or the user chose to leave
        # them: unhook=False)
        self.left_behind = await self.unhook(p) if unhook else []
        self.printers.pop(pid, None)
        key = p.harness()
        await p.close()
        self.conf["printers"] = [c for c in self.conf["printers"]
                                 if c["id"] != pid]
        (self.conf.get("plugins_off") or {}).pop(pid, None)
        await obicomod.gone(pid)
        # Saved now, before its folder goes: a failure further down (a
        # harness that can't be removed) used to leave the printer listed
        # with its settings gone, back at the next start with defaults
        self.save()
        await asyncio.get_event_loop().run_in_executor(
            lowprio.POOL, extensions.REGISTRY.hardware_new, pid, None)
        # (a printer added later under this name gets the same id)
        try:
            cfgmod.DestinationStore(self.data_dir).printer_gone(pid)
        except OSError as e:
            log.warning("[pushraker] Do not disturb still lists %s: %s",
                        pid, e)
        await asyncio.get_event_loop().run_in_executor(
            lowprio.POOL, macros.forget, pid)
        folder = os.path.join(self.data_dir, "printers", pid)
        if os.path.isdir(folder):
            shutil.rmtree(folder, ignore_errors=True)
        gone = ""
        reg = extensions.REGISTRY
        if key != "generic" and reg.installed(key) and not any(
                x.harness() == key for x in self.printers.values()):
            loc = reg.location(key) or ""
            # Only a download of ours (a firmware image's copy stays)
            if reg.install_dir and loc.startswith(reg.install_dir):
                await asyncio.get_event_loop().run_in_executor(
                    lowprio.POOL, reg.remove, key)
                gone = key
        # A connector goes with the last printer that uses it (the
        # Moonraker one also carries the others: kept while any has
        # printers)
        used = {str(x.conf.get("connector") or CONNECTOR)
                for x in self.printers.values()}
        if used & set(OTHER_CONNECTORS):
            used.add(CONNECTOR)
        for cid in (*OTHER_CONNECTORS, CONNECTOR):
            if cid in used or not reg.installed(cid):
                continue
            loc = reg.location(cid) or ""
            if reg.install_dir and loc.startswith(reg.install_dir):
                await asyncio.get_event_loop().run_in_executor(
                    lowprio.POOL, reg.remove, cid)
        self.save()
        return gone

    # -- the Klipper macros (with the user's consent only) --

    async def macro_status(self, p: Printer) -> Dict[str, Any]:
        return await macros.status(p.client, p.component.printer.objects,
                                   p.model())

    async def macro_install(self, p: Printer,
                            restart: bool = True) -> Dict[str, Any]:
        """The macros added; Klipper restarted so they take effect, unless
        it prints (restart False: the caller does it later)."""
        p.component.disk_need()
        r = await macros.install(p.client, p.component.printer.objects,
                                 p.model())
        self.record_added(p, "macros", True)
        p.component.macros_old = None
        if restart:
            r["restarted"] = await macros.restart_if_idle(
                p.client, p.component.printer)
        return r

    async def macro_remove(self, p: Printer) -> Dict[str, Any]:
        r = await macros.remove(p.client, p.component.printer.objects,
                                p.model())
        self.record_added(p, "macros", False)
        p.component.macros_old = None
        return r

    # -- what pushraker added to a printer (kept, so removing a printer
    # knows what to take off without asking it) --

    def record_added(self, p: Printer, what: str, on: bool) -> None:
        added = set(p.conf.get("added") or [])
        if on == (what in added):
            return
        if on:
            added.add(what)
        else:
            added.discard(what)
        p.conf["added"] = sorted(added)
        self.save()

    @staticmethod
    def _settings_of(p: Printer) -> Dict[str, Any]:
        """A printer's settings, from its file while it hasn't connected
        since Pushraker started (none are loaded before that)."""
        if p.component.settings:
            return dict(p.component.settings)
        try:
            return p.component.store.now() if p.component.store else {}
        except OSError:
            return {}

    def added_to(self, p: Printer) -> List[Dict[str, str]]:
        """What pushraker put on this printer, by its own records: the
        macros added from here, the Mainsail sidebar link when the
        printer's settings show it, the HelixScreen plugin it added."""
        added = set(p.conf.get("added") or [])
        s = self._settings_of(p)
        out = []
        if "macros" in added:
            out.append({"id": "macros",
                        "name": i18n.t("srv.host.added.macros"),
                        "label": i18n.t("srv.host.added.macros.long")})
        if s.get("mainsail_link") == "shown":
            out.append({"id": "sidebar",
                        "name": i18n.t("srv.host.added.sidebar"),
                        "label": i18n.t("srv.host.added.sidebar.long")})
        if "helixscreen" in added:
            out.append({"id": "helixscreen",
                        "name": i18n.t("srv.host.added.helixscreen"),
                        "label": i18n.t("srv.host.added.helixscreen.long")})
        return out

    async def unhook_step(self, p: Printer, step: str) -> None:
        """One of them taken off (raises when it can't be)."""
        if step == "macros":
            st = await self.macro_status(p)
            if st["file"] and st["included"] and not st["elsewhere"]:
                await self.macro_remove(p)
            else:
                self.record_added(p, "macros", False)
        elif step == "sidebar":
            msg = await p.component._sidebar_remote(False)
            if "not changed" in i18n.in_english(msg or ""):
                raise RuntimeError(msg)
        elif step == "helixscreen":
            folder = "config/helixscreen/plugins/pushraker"
            mark = await p.client.fetch_text(
                f"/server/files/{folder}/.installed-by-pushraker")
            if mark is not None and mark.split()[2:3] == [
                    getattr(p.client, "saved_agent", p.client.agent)]:
                await p.client.http_json(
                    "DELETE", f"/server/files/directory?path={folder}"
                    "&force=true")
            self.record_added(p, "helixscreen", False)
        else:
            raise ValueError(f"Unknown step {step!r}")

    # -- the web server --

    def app(self) -> web.Application:
        app = web.Application(middlewares=[self._framing, self._auth],
                              client_max_size=20 * 1024 * 1024)
        r = app.router
        r.add_get("/", self.h_index)
        r.add_get("/login", self.h_login_page)
        r.add_post("/login", self.h_login)
        r.add_post("/logout", self.h_logout)
        r.add_get("/api/printers", self.h_printers)
        r.add_get("/api/agree", self.h_agree)
        r.add_get("/api/logging", self.h_logging)
        r.add_post("/api/logging", self.h_logging)
        r.add_post("/api/agree", self.h_agree)
        r.add_post("/api/destinations/reset", self.h_destinations_reset)
        r.add_post("/api/printers", self.h_add)
        r.add_delete("/api/printers/{pid}", self.h_remove)
        r.add_post("/api/printers/{pid}/removal", self.h_removal)
        r.add_get("/api/printers/{pid}/macros", self.h_macros)
        r.add_post("/api/printers/{pid}/macros", self.h_macros_install)
        r.add_delete("/api/printers/{pid}/macros", self.h_macros_remove)
        r.add_get("/api/macros", self.h_macros_text)
        r.add_get("/api/plugins", self.h_plugins)
        r.add_post("/api/plugins", self.h_plugins)
        r.add_post("/api/apply", self.h_apply)
        r.add_post("/api/printers/{pid}/restart", self.h_restart)
        r.add_post("/api/password", self.h_password)
        r.add_get("/api/selfupdate", self.h_selfupdate)
        r.add_post("/api/selfupdate", self.h_selfupdate)
        r.add_post("/api/test", self.h_test)
        r.add_post("/api/backup/read", self.h_backup_read)
        r.add_post("/api/printers/{pid}/address", self.h_address)
        r.add_post("/api/printers/{pid}/login", self.h_new_login)
        r.add_post("/api/printers/{pid}/same", self.h_same)
        r.add_post("/api/printers/{pid}/harness", self.h_harness)
        r.add_post("/api/port", self.h_port)
        r.add_post("/api/address", self.h_own_address)
        r.add_post("/api/timezone", self.h_zone)
        r.add_get("/api/tailscale", self.h_tailscale)
        r.add_post("/api/tailscale", self.h_tailscale)
        r.add_post("/api/probe", self.h_probe)
        r.add_post("/api/scan", self.h_scan)
        r.add_get("/api/history", self.h_history)
        r.add_post("/api/history", self.h_history)
        r.add_get("/api/jobs/{jid}", self.h_job)
        r.add_delete("/api/jobs/{jid}", self.h_job_cancel)
        r.add_post("/api/diagnostics", self.h_diagnostics)
        r.add_post("/api/language", self.h_language)
        r.add_post("/api/diagnostics/send", self.h_diagnostics_send)
        r.add_delete("/api/diagnostics/send", self.h_diagnostics_send_stop)
        r.add_get("/api/diagnostics/info", self.h_diagnostics_info)
        r.add_delete("/api/diagnostics/info", self.h_diagnostics_info)
        r.add_get("/api/diagnostics/file/{name}", self.h_diagnostics_file)
        r.add_get("/api/diagnostics/{jid}", self.h_diagnostics_file)
        r.add_get("/p/{pid}", self.h_page_redirect)
        r.add_get("/p/{pid}/", self.h_page)
        r.add_route("*", "/p/{pid}/server/pushraker/{name:.+}", self.h_api)
        r.add_get("/p/{pid}/machine/system_info", self.h_system_info)
        r.add_get("/p/{pid}/live", self.h_live_page)
        r.add_get("/p/{pid}/live.mjpeg", self.h_live)
        r.add_get("/p/{pid}/live.why", self.h_live_why)
        r.add_get("/p/{pid}/live.mp4", self.h_live_video)
        app.on_startup.append(self._startup)
        app.on_shutdown.append(self._end_streams)
        app.on_cleanup.append(self._cleanup)
        return app

    async def _startup(self, _app: web.Application) -> None:
        self.session = webclient.ClientSession()
        within.on_again()       # (one stopped in this process before)
        earlier.ready()
        sending.threads(SENDING_THREADS)
        # (its own computer, as the printers' pages and a phone reach it)
        obicomod.LINK.own = lambda: str(self.conf.get("address") or "")
        # (debug logging: the memory in use every 30 s)
        debuglog.start_memory_log("standalone")
        # A diagnostics download from before a restart: kept for the rest
        # of its 24 hours
        self._diag_find()
        for cid in dict.fromkeys(str(c.get("connector") or CONNECTOR)
                                 for c in self.conf["printers"]):
            try:
                await self.ensure_connector(name=cid)
            except Exception:
                log.exception("[pushraker] the %s connector", cid)
        later = []
        for conf in self.conf["printers"]:
            try:
                self._add(conf)
            except Exception:
                log.exception("[pushraker] printer %s", conf.get("id"))
                later.append(conf)
        if later:
            # (started without internet: its connector couldn't be
            # downloaded. It stayed off the page until the next restart)
            self._later_task = asyncio.ensure_future(self._add_later(later))
        self._update_task = asyncio.ensure_future(self._update_loop())
        self._disk_task = asyncio.ensure_future(self._disk_watch())

    async def _add_later(self, confs: List[Dict[str, Any]]) -> None:
        """The printers that couldn't be started: tried again (after 30
        seconds, then less and less often, every 10 minutes at most)."""
        wait = 30.
        while confs:
            await asyncio.sleep(wait)
            wait = min(wait * 2, 600.)
            for conf in list(confs):
                if conf not in self.conf["printers"] or \
                        conf.get("id") in self.printers:
                    confs.remove(conf)      # removed, or added again
                    continue
                try:
                    await self.ensure_connector(
                        name=str(conf.get("connector") or CONNECTOR))
                    if conf not in self.conf["printers"] or \
                            conf.get("id") in self.printers:
                        confs.remove(conf)  # (removed while that downloaded)
                        continue
                    self._add(conf)
                    confs.remove(conf)
                    log.info("[pushraker] printer %s started",
                             conf.get("name") or conf.get("id"))
                except Exception as e:
                    log.info("[pushraker] printer %s: still can't start "
                             "(%s)", conf.get("name") or conf.get("id"), e)

    async def _disk_watch(self) -> None:
        """This computer's disk, looked at every minute: almost full
        (diskroom.py), what the printers have too and the log's older file
        go, and Disk almost full says so once, by the first printer (by
        name) that has it on. The notification history stays: it is only
        added to when there is room."""
        from ..component import DISK_AGAIN, DISK_POLL
        again = 0.
        while True:
            await asyncio.sleep(DISK_POLL)
            try:
                again = await self._disk_look(again, DISK_AGAIN)
            except Exception as e:
                log.info("[pushraker] disk not looked at: %s", e)

    async def _disk_look(self, again: float, wait: float) -> float:
        """One look. When to tell again what reached nobody."""
        run = lowprio.run
        note = os.path.join(self.data_dir, "disk_told")

        def look() -> Any:
            if diskroom.low():
                freed = debuglog.drop_old() + sum(
                    p.drop_copies() for p in list(self.printers.values()))
                diskroom.forget()
                if freed:
                    log.info("[pushraker] disk almost full: %s of its own "
                             "deleted", diskroom.size_text(freed))
            return diskroom.space(), diskroom.low(), os.path.exists(note)
        sp, low, told = await run(look)
        first = next((p.component for p in sorted(
            self.printers.values(), key=lambda x: x.display_name().lower())
            if "disk_full" in p.component.rows), None)
        if not low:
            if told and first is not None:
                await run(first._disk_note, note, False)
            self._disk_said = False
            return 0.
        if told or self._disk_said or first is None or \
                time.monotonic() < again:
            return again
        log.warning("[pushraker] disk almost full: %s left",
                    diskroom.size_text(sp.free))
        if await first.disk_full(sp, {}, computer=True):
            self._disk_said = True
            await run(first._disk_note, note, True)
        return time.monotonic() + wait

    # Told since the start (its file, disk_told, may not have been written)
    _disk_said = False
    _disk_task: Any = None

    # What is stored for the user (POST): refused on a full disk before
    # anything is written, saying that nothing was saved
    SAVES = re.compile(
        r"/api/(printers|apply|agree|password|port|address|language|"
        r"tailscale|logging|plugins|history|destinations/reset|"
        r"printers/[^/]+/(address|login|same|harness))$")

    async def _not_saved(self, request: web.Request) -> str:
        """Why this request can't be done on a full disk ("" otherwise)."""
        if request.method != "POST" or not self.SAVES.match(request.path):
            return ""
        try:
            diskroom.need_save()
            return ""
        except diskroom.Full as e:
            from ..component import NOT_SAVING
            try:
                action = (await request.json() or {}).get("action")
            except Exception:
                action = ""
            return "" if action in NOT_SAVING else str(e)

    async def _update_loop(self) -> None:
        """Check for updates automatically: a while after start, then once
        a day. Pushraker updates goes out once, from the first printer (by
        name) that has it on (it names no printer). Plugins and harnesses
        are checked even where Pushraker doesn't update itself."""
        # An update that was taken back: said soon after the start, once,
        # by the first printer (by name) that has Pushraker errors on
        # (one whose settings aren't read yet, because it hasn't been
        # reached, can't tell: it asks at its first ready, as long as
        # nobody has said it)
        await asyncio.sleep(TAKEN_BACK_AFTER)
        selfupdate.back_due = True
        waits = False
        for p in sorted(self.printers.values(),
                        key=lambda x: x.display_name().lower()):
            comp = getattr(p, "component", None)
            said = comp.update_taken_back() if comp is not None else False
            if said:
                break
            waits = waits or said is None
        else:
            if not waits:
                selfupdate.back_said()
        await asyncio.sleep(selfupdate.AUTO_FIRST)
        info: Dict[str, Any] = {}

        def parts() -> List[Any]:
            return [c for p in sorted(
                self.printers.values(), key=lambda x: x.display_name().lower())
                for c in [getattr(p, "component", None)] if c is not None]

        async def tell(look: bool) -> None:
            nonlocal info
            try:
                if look:
                    info = await selfupdate.check() \
                        if selfupdate.checks_itself() else {}
                comps = parts()
                for comp in comps:
                    if await comp.pushraker_update(info, [
                            c.settings for c in comps if c is not comp]):
                        break
            except Exception as e:
                log.info("[pushraker] update check: %s", e)
            try:
                await self.plugin_updates_check(look)
            except Exception as e:
                log.info("[pushraker] plugin update check: %s", e)
        while True:
            await selfupdate.day(tell, lambda: {
                (id(c), name) for c in parts() for name in c.updates_held()})

    async def plugin_updates_check(self, look: bool = True) -> None:
        """The daily check, for plugins: the newest list read (look), each new
        update notified once, from the first printer (by name) that has
        Pushraker updates on."""
        reg = extensions.REGISTRY
        if not any(reg.auto(i) and reg.installed(i) and reg.updatable(e)
                   for i, e in reg.catalog.items()):
            return
        if look:
            await asyncio.get_event_loop().run_in_executor(
                lowprio.POOL, reg.check_updates)
        for p in list(self.printers.values()):
            comp = getattr(p, "component", None)
            if comp is not None:
                await comp.plugin_owed()
        for u in reg.unnotified():
            for p in sorted(self.printers.values(),
                            key=lambda x: x.display_name().lower()):
                comp = getattr(p, "component", None)
                if comp is not None and await comp.plugin_update(u):
                    await asyncio.get_event_loop().run_in_executor(
                        lowprio.POOL, reg.mark_notified, u["id"],
                        u["latest"])
                    break

    async def _end_streams(self, _app: web.Application) -> None:
        """Pushraker stops: the live cameras end. They never end by
        themselves, and the stop waits for what is still being answered: a
        minute, and Docker kills Pushraker after 10 seconds."""
        for task in list(self._streams):
            task.cancel()

    @contextlib.contextmanager
    def _streaming(self) -> Iterator[None]:
        """This request is one that never ends by itself (_end_streams)."""
        task = asyncio.current_task()
        self._streams.add(task)
        try:
            yield
        finally:
            self._streams.discard(task)

    async def _cleanup(self, _app: web.Application) -> None:
        if self._update_task is not None:
            self._update_task.cancel()
        if self._disk_task is not None:
            self._disk_task.cancel()
        if self.__dict__.get("_later_task") is not None:
            self._later_task.cancel()
        up = (self.__dict__.get("_diag_file") or {}).get("up")
        if up is not None:
            # (its thread would keep Pushraker from ending until the whole
            # file is sent)
            up.stop()
        within.soon()
        # (all at once: one that was just switched off takes a second)
        await asyncio.gather(*(p.close() for p in self.printers.values()),
                             return_exceptions=True)
        if self.session is not None:
            await self.session.close()

    async def _framing(self, request: web.Request, handler: Any) -> Any:
        """Every answer says that only Pushraker's own pages may show it
        in a frame (another site's page with the settings in a frame,
        unseen, has the user's clicks land on them), and that it is of
        the kind it says it is. Not the camera bridge's page and video:
        nothing to press on them, and a dashboard may show them."""
        try:
            resp = await handler(request)
        except web.HTTPException as e:
            self._framed(request, e)
            raise
        self._framed(request, resp)
        return resp

    @staticmethod
    def _framed(request: web.Request, resp: Any) -> None:
        # (a video already being sent has its headers out)
        if getattr(resp, "prepared", False):
            return
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        if not LIVE.match(request.path):
            resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
            resp.headers.setdefault("Content-Security-Policy",
                                    "frame-ancestors 'self'")

    async def _auth(self, request: web.Request, handler: Any) -> Any:
        hook = bool(HOOK.match(request.path))
        if not ANY_NAME.match(request.path) and not door.known_name(
                request.headers, self._own_name):
            return self._unknown_name(request)
        if request.method not in door.READS and not hook:
            # Another site's page posting here (CSRF): Pushraker's own
            # page sends its key; without it, browsers say where a
            # request comes from, and programs (curl) aren't browsers
            # (door.py)
            if not door.has_key(request.headers.get(door.HEADER)) and \
                    not door.has_key(request.query.get(door.ARG)) and \
                    not door.from_here(request.headers, request.host):
                return web.json_response({"error": {
                    "message": i18n.t("srv.host.door.site")}}, status=403)
        if OPEN.match(request.path) and not hook and \
                request.can_read_body and (
                    request.content_length is None
                    or request.content_length > OPEN_BODY):
            return web.json_response({"error": {
                "message": i18n.t("srv.host.door.large")}}, status=413)
        if OPEN.match(request.path) and not hook:
            # (unpacked: 16 KB can be 16 MB)
            request.limit(OPEN_BODY)
        if OPEN.match(request.path) or self.authorised(request):
            # (?lang=: from a page opened as ?klingon; its answer's texts
            # in it, i18n.asked)
            lang = await i18n.prepare(request.query.get("lang"))
            with i18n.asked(lang, request.method in ("GET", "HEAD")):
                refused = await self._not_saved(request)
                if refused:
                    return web.json_response({"error": {
                        "message": refused}}, status=507)
                return await handler(request)
        # (the Diagnostics ready link: opened in a phone's browser, so
        # the login page, then the file)
        if (request.path.startswith("/api/") and not request.path
                .startswith("/api/diagnostics/file/")) or (
                request.path.startswith("/p/")
                and "/server/" in request.path):
            return web.json_response(
                {"error": {"message": i18n.t("srv.host.door.login")}},
                status=401)
        raise web.HTTPFound("/login?next=" + request.path)

    def _printer(self, request: web.Request) -> Printer:
        p = self.printers.get(request.match_info["pid"])
        if p is None:
            raise web.HTTPNotFound(text=i18n.t("srv.host.no_printer"))
        hostlog.PRINTER.set(p.display_name())
        return p

    async def h_index(self, request: web.Request) -> web.Response:
        # With printers, the Pushraker tabs are in every printer's page (one
        # Save & Apply for everything): the first one's, at Printers
        if self.printers:
            first = sorted(self.printers.values(), key=lambda x: str(
                x.display_name()).lower())[0]
            # (an address's ?klingon goes with it)
            raise web.HTTPFound(f"/p/{first.id}/" + (
                "?" + request.query_string if request.query_string else "")
                + "#printers")
        countdown = "<script>window.PUSHRAKER_COUNTDOWN=%d;" \
            "window.PUSHRAKER_KEY=%s;</script></head>" % (
                self.countdown(), json.dumps(door.KEY))

        def page() -> str:
            return door.in_page(i18n.localize(
                INDEX_HTML.replace("</head>", countdown, 1),
                i18n.by_argument(request.query) or None))
        return web.Response(text=await lowprio.run(page),
                            content_type="text/html")

    async def h_login_page(self, request: web.Request) -> web.Response:
        if not self.conf.get("password"):
            # (nothing to log in to)
            nxt = str(request.query.get("next") or "/")
            raise web.HTTPFound(nxt if NEXT_RE.match(nxt) else "/")
        return self._login_page(request)

    @staticmethod
    def _login_page(request: web.Request, error: str = "",
                    status: int = 200) -> web.Response:
        """The login page, in this Pushraker's language (or the one the
        address asks for), with its own texts only: whoever opens it isn't
        signed in yet."""
        page = i18n.localize(LOGIN_HTML,
                             i18n.by_argument(request.query) or None, only="")
        if error:
            page = page.replace("<!--err-->", "<p class=err>"
                                + html_escape(error, quote=False) + "</p>")
        return web.Response(text=page, content_type="text/html",
                            status=status)

    async def h_login(self, request: web.Request) -> web.Response:
        form = await request.post()
        nxt = str(request.query.get("next") or "/")
        if not NEXT_RE.match(nxt):
            nxt = "/"
        who = login_source(visitor(
            request.remote or "",
            ",".join(request.headers.getall("X-Forwarded-For", [])),
            self.hand().get("trusted_proxies") or ""))
        wait = self.login_wait(who)
        if wait < 0:
            return self._login_page(request, i18n.t(
                "srv.host.login.wait", n=int(-wait) + 1), 429)
        # Counted before it's checked (the check takes a while, and tries
        # sent together would all get in under the limit)
        self._logins[who][0] += 1
        if wait:
            await asyncio.sleep(wait)
        # Not more than LOGIN_CHECKS_MAX at once, from all addresses
        if self._checking >= LOGIN_CHECKS_QUEUE:
            return self._login_page(
                request, i18n.t("srv.host.login.busy"), 429)
        if self._check_turn is None:
            self._check_turn = asyncio.Semaphore(LOGIN_CHECKS_MAX)
        self._checking += 1
        try:
            async with self._check_turn:
                right = await self.check_password(
                    str(form.get("password") or ""))
        finally:
            self._checking -= 1
        if not right:
            self.wrong_password(who)
            await asyncio.sleep(1)
            return self._login_page(
                request, i18n.t("srv.host.login.wrong"), 401)
        self._logins.pop(who, None)
        resp = web.HTTPFound(nxt)
        exp = int(time.time()) + SESSION_DAYS * 86400
        resp.set_cookie(COOKIE, self._token(exp), max_age=SESSION_DAYS
                        * 86400, httponly=True, samesite="Lax")
        raise resp

    def wrong_password(self, source: str) -> None:
        """A wrong password, from any address: more than LOGIN_ALERT of
        them within LOGIN_ALERT_WINDOW send a Pushraker error, at most
        LOGIN_ALERT_PER_HOUR an hour."""
        now = time.monotonic()
        # (the past hour's, the oldest dropped from the front)
        while self._wrong_times and now - self._wrong_times[0] >= 3600.:
            self._wrong_times.popleft()
        self._wrong_times.append(now)
        recent = sum(1 for t in self._wrong_times
                     if now - t < LOGIN_ALERT_WINDOW)
        if recent <= LOGIN_ALERT or (
                self._wrong_told and now - self._wrong_told < LOGIN_ALERT_GAP):
            return
        self._wrong_told = now
        hour = len(self._wrong_times)
        for p in sorted(self.printers.values(),
                        key=lambda x: x.display_name().lower()):
            comp = getattr(p, "component", None)
            if comp is not None and "pushraker_error" in (comp.rows or {}):
                comp._pushraker_error(
                    i18n.t("srv.host.login.alert.title"),
                    i18n.t("srv.host.login.alert.text", n=hour,
                           address=source),
                    key="login")
                return
        log.warning("[pushraker] %d wrong passwords in the past hour, the "
                    "last from %s", hour, source)

    def login_wait(self, who: str) -> float:
        """How long a login from address `who` waits before its password
        is looked at: nothing until LOGIN_TRIES wrong ones in a row from
        it, then a second more for each further one, up to
        LOGIN_SLOW_MAX. Its logins wait one after another (many sent
        together don't share one wait). Negative, minus the seconds to
        wait, when its logins already waiting would take longer than
        LOGIN_QUEUE_MAX: refused."""
        now = time.monotonic()
        rec = self._logins.get(who)
        if rec is None:
            if len(self._logins) >= LOGIN_ADDRESSES:
                oldest = min(self._logins, key=lambda a: self._logins[a][2])
                del self._logins[oldest]
            rec = self._logins[who] = [0, 0.0, now]
        rec[2] = now
        over = rec[0] - LOGIN_TRIES + 1
        if over <= 0:
            return 0.0
        start = max(now, rec[1])
        if start - now > LOGIN_QUEUE_MAX:
            return -(start - now - LOGIN_QUEUE_MAX)
        rec[1] = start + min(LOGIN_SLOW_MAX, float(over))
        return rec[1] - now

    async def h_logout(self, request: web.Request) -> web.Response:
        """Logging out ends every session (every browser signed in): the
        key the sessions are signed with is replaced."""
        if self.conf.get("password") and self.authorised(request):
            self.conf["secret"] = secrets.token_hex(32)
            self.save()
        resp = web.HTTPFound("/login")
        resp.del_cookie(COOKIE)
        raise resp

    def harnesses(self) -> List[Dict[str, str]]:
        """Every harness one can choose for a printer, by name."""
        reg = extensions.REGISTRY
        third = reg.third_party()
        out = [{"id": i, "name": m.get("name") or i,
                # Listed by maker, one line per model it covers
                "maker": m.get("maker") or "",
                "models": list(m.get("models") or []),
                # Moonraker or Bambu Lab: which protocol it's for
                "connector": m.get("connector") or CONNECTOR,
                # Models it should work with, untested yet
                "experimental": list(m.get("experimental") or []),
                # The plugins for hardware every printer of its models
                # has (the X1's RTSP camera: FFmpeg), which adding a
                # printer asks about where nothing is read from it first
                "plugins": reg.suggestions(
                    [str(x) for x in m.get("hardware") or []], False),
                "third_party": i in third}
               for i, m in list(reg.catalog.items()) + list(third.items())
               if m.get("kind") == "harness" and not is_connector(i)]
        return sorted(out, key=lambda h: h["name"].lower())

    def _printer_lock(self, pid: str) -> asyncio.Lock:
        """One reconnect of a printer at a time."""
        locks = self.__dict__.setdefault("_printer_locks", {})
        if pid not in locks:
            locks[pid] = asyncio.Lock()
        return locks[pid]  # type: ignore[no-any-return]

    async def h_harness(self, request: web.Request) -> web.Response:
        """A printer's harness changed after it was added (its General tab,
        on Save & Apply): "" detects it again; its connector stays. The
        harness is downloaded if needed, then the printer reconnected, its
        settings unchanged."""
        p = self._printer(request)
        body = await request.json()
        harness = str(body.get("harness") or "")
        conn = p.conf.get("connector") or CONNECTOR
        reg = extensions.REGISTRY
        if harness and harness != conn:
            man = reg.manifest(harness)
            if not man or man.get("kind") != "harness" or \
                    (man.get("connector") or CONNECTOR) != conn:
                return web.json_response({"error": {"message": i18n.t(
                    "srv.host.harness.none", connector=conn,
                    name=repr(harness))}}, status=400)
            if harness in reg.catalog and not reg.installed(harness):
                lines: List[str] = []
                await asyncio.get_event_loop().run_in_executor(
                    lowprio.POOL, reg.install, harness, lines)
        async with self._printer_lock(p.id):
            # (two saves at once: the second waits, and reconnects the
            # printer the first one left, not one already closed. Two
            # connections to one printer sent everything twice)
            if self.printers.get(p.id) is None:
                # (removed)
                raise web.HTTPNotFound(text=i18n.t("srv.host.no_printer"))
            p = self.printers[p.id]
            if harness:
                p.conf["harness"] = harness
            else:
                p.conf.pop("harness", None)
            self.save()
            await p.close()
            self.printers.pop(p.id, None)
            self._add(p.conf)
        return web.json_response({"harness": harness,
                                  "line": harness_line(harness, conn)})

    async def h_address(self, request: web.Request) -> web.Response:
        """A printer's new address (its General tab, next to the name): it
        must answer there; then reconnected, its settings unchanged."""
        p = self._printer(request)
        body = await request.json()
        address = scan.bare(body.get("address"))
        if not scan.is_ip_address(address):
            return web.json_response({"error": {"message": i18n.t(
                "srv.host.printer.address.bad")}}, status=400)
        why = scan.no_web_address(address)
        if why:
            return web.json_response({"error": {"message": why}}, status=400)
        key = p.conf.get("api_key") or ""
        r = await scan.probe(self.session, address,
                             {"X-Api-Key": key} if key else {},
                             str(p.conf.get("connector") or ""))
        if not r.get("found") or not r.get("url"):
            return web.json_response({"error": {"message": r.get("error") or
                                      i18n.t("srv.host.printer.address.none",
                                             address=address)}},
                                     status=400)
        # A printer of another kind there, or another Bambu Lab, Elegoo or
        # Anycubic printer than this one (its serial number): this one's
        # settings, plugins and way of connecting aren't that one's
        kind = str(p.conf.get("connector") or CONNECTOR)
        serial = str(p.conf.get("username") or "").upper()
        if kind != str(r.get("kind") or CONNECTOR) or (
                kind == "elegoo" and p.way() != str(r.get("way") or "")) or (
                kind in ("bambu", "elegoo", "anycubic", "prusa") and serial
                and r.get("serial")
                and str(r["serial"]).upper() != serial):
            return web.json_response({"error": {"message": i18n.t(
                "srv.host.printer.address.other", address=address)}},
                status=400)
        # (another printer answering at that address now. One that's off,
        # its old address given to this one by the router, doesn't hold it)
        other = next((o for o in self.printers.values()
                      if o.id != p.id and o.conf.get("url") == r["url"]
                      and o.summary().get("connected")), None)
        if other is not None:
            return web.json_response({"error": {"message": i18n.t(
                "srv.host.printer.address.taken",
                name=other.display_name(), address=address)}}, status=400)
        async with self._printer_lock(p.id):
            if self.printers.get(p.id) is None:
                # (removed)
                raise web.HTTPNotFound(text=i18n.t("srv.host.no_printer"))
            p = self.printers[p.id]
            if r["url"] != p.conf["url"]:
                conf, was = p.conf, dict(p.conf)
                # Its links (remote access IP or hostname) on its old
                # address: on the new one, or they open the old
                links = self._settings_of(p)
                old_host = scan.host_of(was["url"]).lower()
                new_host = scan.host_of(r["url"])
                moved = bool(old_host) and new_host.lower() != old_host \
                    and str(links.get("remote_host") or cfgmod.link_host(
                        links)).strip().strip("[]").lower() == old_host
                conf["url"] = r["url"]
                Identity.forget(conf)
                await p.close()
                self.printers.pop(p.id, None)
                try:
                    self._add(conf)
                except Exception as e:
                    # (never left out: as it was, at its old address)
                    logging.exception("[pushraker] %s", r["url"])
                    self.printers.pop(p.id, None)
                    conf.clear()
                    conf.update(was)
                    self._add(conf)
                    return web.json_response(
                        {"error": {"message": str(e) or type(e).__name__}},
                        status=500)
                self.save()
                if moved:
                    try:
                        await self.printers[p.id].component._ep_config(
                            Request("POST", {"remote_host": new_host}))
                    except Exception:
                        # (the address is changed all the same)
                        logging.exception("[pushraker] remote_host")
        return web.json_response({"address": scan.host_of(r["url"]),
                                  "url": r["url"]})

    # What each kind of login (Printer.login) is kept as and looks like
    LOGINS = {"bambu": ("password", r"\S{4,16}"),
              "cc2": ("password", r"\S{4,64}"),
              "prusa": ("password", r"\S{1,64}"),
              "octoprint": ("api_key", r"[\x21-\x7e]{8,200}"),
              "key": ("api_key", r"[\x21-\x7e]{1,200}"),
              "user": ("password", r"(?s).{1,1000}")}

    async def _new_login_refused(self, p: Printer, kind: str,
                                 word: str, user: str = "") -> str:
        """Why the printer refuses this new code, key or password, asked
        before it is stored; "": it takes it, it doesn't answer now, or
        only its own connection can tell (Bambu Lab, Elegoo)."""
        at = str(p.conf["url"])
        if p.other():
            return ""           # (never sent to another printer)
        if kind == "prusa":
            r = await scan.probe_prusa(self.session, scan.address_of(at),
                                       password=word)
            return i18n.t("srv.host.printer.login.prusa") \
                if r.get("key_ok") is False else ""
        if kind == "octoprint":
            r = await scan.probe_octoprint(
                self.session, scan.address_of(at), {"X-Api-Key": word})
            return i18n.t("srv.host.printer.login.octoprint") \
                if r.get("key_ok") is False else ""
        if kind == "key":
            r = await scan.probe(self.session, scan.address_of(at),
                                 {"X-Api-Key": word})
            return i18n.t("srv.host.printer.login.key") \
                if r.get("login") else ""
        if kind == "user":
            try:
                await self._auth_headers({
                    "address": scan.address_of(at), "password": word,
                    "username": user or p.conf.get("username")})
            except ValueError:
                return i18n.t("srv.host.printer.login.user")
        return ""

    async def _again(self, pid: str, **new: Any) -> Printer:
        """A printer reconnected, with `new` in its record; its settings
        stay."""
        async with self._printer_lock(pid):
            if self.printers.get(pid) is None:
                # (removed)
                raise web.HTTPNotFound(text=i18n.t("srv.host.no_printer"))
            p = self.printers[pid]
            p.conf.update(new)
            self.save()
            await p.close()
            self.printers.pop(pid, None)
            return self._add(p.conf)

    async def h_new_login(self, request: web.Request) -> web.Response:
        """Another access code, API key or password for a printer that is
        added already (its General tab, on Save & Apply): one that the
        printer refuses isn't kept. The stored one is never given out."""
        p = self._printer(request)
        body = await request.json()
        word = str(body.get("login") or "")
        kind = p.login()
        # A Moonraker user's name, changed or (empty) no login any more
        user = str(body.get("user", p.conf.get("username") or "")).strip() \
            if kind == "user" else ""
        if kind == "user" and not user:
            return await self._no_login(p)
        if kind == "user" and not word:
            word = str(p.conf.get("password") or "")
        if kind != "user":
            # (a password stays as it was typed)
            word = addresses.seen(word) if kind in ("key", "octoprint") \
                else word.strip()

        def no(why: str) -> web.Response:
            return web.json_response({"error": {"message": why}}, status=400)
        if not kind:
            return no(i18n.t("srv.host.printer.login.none"))
        field, like = self.LOGINS[kind]
        if not re.fullmatch(like, word):
            return no(i18n.t("srv.host.printer.login.bad"))
        why = await self._new_login_refused(p, kind, word, user)
        if why:
            return no(i18n.t("srv.host.add.login.wrong")
                      if kind == "user" else why)
        was = p.conf.get(field) or ""
        p = await self._again(p.id, **dict(
            {field: word}, **({"username": user} if user else {})))
        up = p.client.connected
        said = await self._first_try(p)
        if not up.is_set() and kind in ("bambu", "cc2") and \
                "refused the access code" in i18n.in_english(said):
            if was and was != word:
                await self._again(p.id, **{field: was})
            return no(i18n.t("srv.host.printer.login.code"))
        return self._login_line(p, said)

    @staticmethod
    async def _answered(p: Printer) -> None:
        """Until a printer just added is connected. Raises TimeoutError at
        once when it refuses its access code: waiting changes nothing."""
        while not p.client.connected.is_set():
            if "refused the access code" in i18n.in_english(
                    p.client.last_error or ""):
                raise asyncio.TimeoutError
            await asyncio.sleep(.2)

    @staticmethod
    async def _first_try(p: Printer) -> str:
        """A printer just reconnected: until its first try is over, one way
        or the other. Why it isn't connected, "" when it is."""
        for _ in range(100):
            if p.client.connected.is_set() or p.client.last_error:
                break
            await asyncio.sleep(.2)
        return p.client.last_error or ""

    @staticmethod
    def _login_line(p: Printer, said: str) -> web.Response:
        # (waits: the page says only that, not that all is well)
        there = p.client.connected.is_set()
        return web.json_response({"waits": not there, "line": i18n.t(
            "srv.host.printer.login.connected") if there else i18n.t(
                "srv.host.printer.login.waiting", error=said or i18n.t(
                    "srv.host.printer.login.trying"))})

    async def _no_login(self, p: Printer) -> web.Response:
        """The user name emptied: the printer is reached without a login,
        if it takes that."""
        r = await scan.probe(self.session, scan.address_of(
            str(p.conf["url"])), {})
        if not r.get("found"):
            # (whether it can do without can't be told now)
            return web.json_response({"error": {"message": i18n.t(
                "srv.host.printer.login.offline")}}, status=400)
        if r.get("login"):
            return web.json_response({"error": {"message": i18n.t(
                "srv.host.printer.login.needed")}}, status=400)
        p = await self._again(p.id, username="", password="")
        return self._login_line(p, await self._first_try(p))

    async def h_same(self, request: web.Request) -> web.Response:
        """"It's the same printer" (its General tab): what answers at its
        address is this printer, whatever was replaced in it."""
        p = self._printer(request)
        async with self._printer_lock(p.id):
            if self.printers.get(p.id) is None:
                raise web.HTTPNotFound(text=i18n.t("srv.host.no_printer"))
            p = self.printers[p.id]
            if p.identity.other is not None:
                p.identity.same_printer()
                await p.close()
                self.printers.pop(p.id, None)
                p = self._add(p.conf)
        try:
            await asyncio.wait_for(p.client.connected.wait(), 10)
        except asyncio.TimeoutError:
            pass
        return web.json_response(p.summary())

    async def h_test(self, request: web.Request) -> web.Response:
        """Send Test from the Pushraker page: every destination that's on,
        as saved (through a printer: destinations are every printer's)."""
        first = sorted(self.printers.values(),
                       key=lambda p: p.conf.get("name", "").lower())
        if not first:
            return web.json_response({"ok": False, "lines": [
                i18n.t("srv.host.test.no_printer")]})
        comp = first[0].component
        try:
            res = await comp._run_test(dict(comp.settings, enabled=True,
                                            name="pushraker"))
        except cfgmod.ConfigError as e:
            return web.json_response({"ok": False, "lines": [str(e)]})
        return web.json_response(res)

    async def h_history(self, request: web.Request) -> web.Response:
        """Pushraker › History: every printer's notifications together,
        newest first, each with whose it is ("printer": its id; the system
        notifications are told by their row). POST {clear: {system: bool,
        printers: [ids]}}: those deleted, at once."""
        loop = asyncio.get_event_loop()
        hs = [(p, p.component.history) for p in self.printers.values()
              if getattr(p, "component", None) is not None
              and getattr(p.component, "history", None) is not None]
        if request.method == "POST":
            try:
                body = await request.json()
            except Exception:
                body = {}
            what = (body or {}).get("clear") or {}
            ids = {str(i) for i in what.get("printers") or []}
            for p, h in hs:
                own, system = p.id in ids, bool(what.get("system"))
                if own and system:
                    await loop.run_in_executor(lowprio.POOL, h.clear)
                elif own or system:
                    await loop.run_in_executor(
                        lowprio.POOL, h.clear, "own" if own else "system")
        q = request.query
        whose = str(q.get("filter") or "")
        hist = {p.id: h for p, h in hs}

        def one_page() -> Dict[str, Any]:
            # Every printer's together, newest first, chosen by whose it
            # is from each entry's rid file: only the page shown is read
            # ('' all, 'sys' the system notifications, or a printer's id)
            listed, owners, sys_n = [], [], 0
            for p, h in hs:
                idx = h.index()
                own = 0
                for ident, rid in idx:
                    is_sys = rid in history.SYSTEM_ROWS
                    sys_n += is_sys
                    own += not is_sys
                    if not whose or (whose == "sys" and is_sys) or (
                            whose == p.id and not is_sys):
                        listed.append((ident, rid, p.id))
                owners.append({"id": p.id, "name": str(p.display_name()),
                               "count": own})
            listed.sort(key=lambda x: x[0], reverse=True)

            def read(pid: str, ident: str) -> Optional[Dict[str, Any]]:
                d = hist[pid].read(ident)
                if d is not None:
                    d["printer"] = pid
                return d
            out = history.page(listed, read, q.get("page"),
                               q.get("per") or 9)
            totals = history.totals()
            out.update({"owners": owners, "system": sys_n,
                        "counts": {"sys": sys_n},
                        "totals": totals, "size": totals["size"]})
            return out
        out = await loop.run_in_executor(lowprio.POOL,
                                         i18n.carried(one_page))
        out.update({"keep": history.KEEP, "mb": history.MB,
                    "cap": history.cap()})
        return web.json_response(out)

    async def h_backup_read(self, request: web.Request) -> web.Response:
        """A backup file read without a printer (Restore before the first
        printer is added): its printers, to add them first."""
        try:
            body = await request.json()
            rd = cfgmod.backup_read((body or {}).get("backup"))
        except cfgmod.ConfigError as e:
            return web.json_response({"error": {"message": str(e)}},
                                     status=400)
        except Exception:
            return web.json_response(
                {"error": {"message": i18n.t("srv.host.backup.bad")}},
                status=400)
        return web.json_response(rd)

    async def h_logging(self, request: web.Request) -> web.Response:
        """Debug logging from Pushraker's own page, before any printer is
        added (21 Dec): the same as a printer page's (one state for the
        whole process). GET the state; POST {debug} turns it on or off at
        once, {mb} sets its log's maximum size."""
        if request.method == "POST":
            try:
                args = await request.json()
            except Exception:
                args = {}
            if not isinstance(args, dict):
                args = {}
            if args.get("mb") is not None:
                try:
                    debuglog.set_mb(args.get("mb"))
                except ValueError as e:
                    return web.json_response(
                        {"error": {"message": str(e)}}, status=400)
            if "debug" in args:
                debuglog.set_debug(cfgmod.truthy(args.get("debug")))
        return web.json_response({"debug": debuglog.debug,
                                  "mb": debuglog.debug_mb,
                                  "free_mb": debuglog.free_mb()})

    async def h_agree(self, request: web.Request) -> web.Response:
        """The no-warranty notice (first launch): agreed to or not, kept in
        standalone.json for this whole install."""
        body: Dict[str, Any] = {}
        if request.method == "POST":
            try:
                body = await request.json()
            except Exception:
                body = {}
        if request.method == "POST" and isinstance(body, dict) \
                and body.get("reset"):
            # Reset: asked again, as on a new install
            self.conf.pop("agreed", None)
            self.save()
        elif request.method == "POST" and not self.conf.get("agreed"):
            self.conf["agreed"] = time.strftime("%Y-%m-%d %H:%M:%S")
            self.save()
        return web.json_response({"agreed": bool(self.conf.get("agreed"))})

    @staticmethod
    def _opened_at(request: web.Request) -> str:
        """The address a browser used. (Docker: not the container's own,
        which nothing else can reach.)"""
        return "" if in_docker() and not request.headers.get("Host") else \
            request.host

    async def _network(self, request: web.Request) -> str:
        """The network Scan looks through."""
        await scan.learn_name(self._opened_at(request))
        return scan.network_guess(
            self._opened_at(request), str(self.conf.get("address") or ""),
            in_docker())

    # The page was opened at the Pushraker address since Pushraker started
    _port_seen = False

    def _learn_port(self, request: web.Request) -> None:
        """The port browsers reach this on (Docker's -p 8080:4665 isn't the
        port this listens on), for the links in notifications and the
        sidebar's: seen at the Pushraker address, which those links have.
        One seen at another address can be an SSH tunnel's or a proxy's: it
        counts only in Docker, until the page was opened at the Pushraker
        address (public_port_at), and when it's Pushraker's own port."""
        opened = self._opened_at(request)
        seen = browser_port(opened)
        if not seen or request.headers.get(
                "X-Forwarded-Proto", "").lower() == "https":
            return          # (the links are http://)
        addr = str(self.conf.get("address") or "").lower()
        there = bool(addr) and \
            browser_host(opened).lower() == addr
        if not there:
            if in_docker():
                # (known from before this start: a container made anew can
                # have another -p. A tunnel ends at this computer)
                if addr and self.conf.get("public_port_at") == addr and (
                        self._port_seen
                        or not browser_host(opened)):
                    return
            elif seen != int(self.conf.get("port") or PORT):
                return
        self._port_seen = self._port_seen or there
        new = dict({"public_port": seen},
                   **({"public_port_at": addr} if there else {}))
        if any(self.conf.get(k) != v for k, v in new.items()):
            self.conf.update(new)
            self.save()

    async def h_printers(self, request: web.Request) -> web.Response:
        changed = False
        if not self.conf.get("address"):
            # The pushraker address, by default: the one this browser used
            # (not a loopback: a printer can't reach that)
            guess = browser_host(self._opened_at(request))
            if guess:
                self.conf["address"] = guess
                changed = True
        try:
            if changed:
                self.save()
            self._learn_port(request)
        except OSError as e:
            # (nobody asked for it: the page opens all the same)
            log.info("[pushraker] %s can't be written: %s", self.path, e)
        return web.json_response({
            "printers": sorted((p.summary() for p in self.printers.values()),
                               key=lambda x: x["name"].lower()),
            "password": bool(self.conf.get("password")),
            "port": int(self.conf.get("port") or PORT),
            "address": str(self.conf.get("address") or ""),
            "timezone": self.zone(),
            # (its disk almost full: in red on the page)
            "disk": self.disk_line(),
            "docker": in_docker(),
            "port_fixed": self.port_fixed,
            "harnesses": self.harnesses(),
            "network": await self._network(request),
            # Where every printer's notifications go (edited on a printer's
            # page): names and whether each is set up and on (green
            # dot) or set up and off (red dot)
            "destinations": [
                {"id": d["id"], "name": d["name"],
                 "on": bool(d["enabled"]) and cfgmod.dest_ready({}, d),
                 "off": not d["enabled"] and cfgmod.dest_ready({}, d)}
                for d in cfgmod.DestinationStore(self.data_dir).load()],
            # (what the page sends with a request that changes something)
            "page_key": door.KEY,
            "version": __version__})

    @staticmethod
    def disk_line() -> str:
        sp = diskroom.space() if diskroom.low() else None
        return "" if sp is None else i18n.t(
            "srv.disk.page_computer", free=diskroom.size_text(sp.free))

    def _dests_gone(self, gone: Set[str],
                    but: Optional[Printer] = None) -> None:
        """Destinations removed (ids): out of the system notifications'
        settings and every other printer's (but: the one whose save it
        was), so the next one added, which may get the same id, doesn't
        get an old topic. A printer that fails is only logged."""
        if not gone:
            return
        if cfgmod.drop_destinations(self.conf.get("universal") or {}, gone):
            self.save()
        for p in list(self.printers.values()):
            store = getattr(p.component, "store", None)
            if p is but or store is None:
                continue
            try:
                store.forget_destinations(gone)
            except Exception as e:
                log.warning("[pushraker] %s: removed destinations' topics "
                            "not cleared: %s", p.display_name(), e)

    async def _off_without_dests(self) -> List[str]:
        """Notifications off on each printer that has them on and nowhere
        left to send them: as they were, every save for it would be
        refused until a destination is added. The names of those; one that
        fails is only logged."""
        out: List[str] = []
        for p in list(self.printers.values()):
            try:
                now = p.component.store.now() if p.component.store else {}
                if now.get("destinations") or not now.get("enabled"):
                    continue
                # (one added meanwhile: left on)
                await p.component._save(
                    lambda s: {} if s.get("destinations")
                    else {"enabled": False}, own_only=True)
                if not p.component.settings.get("enabled"):
                    out.append(p.display_name())
            except Exception as e:
                log.warning("[pushraker] %s: notifications not turned off "
                            "after the last destination was removed: %s",
                            p.display_name(), e)
        return sorted(out, key=str.lower)

    async def h_destinations_reset(self, request: web.Request
                                   ) -> web.Response:
        """Reset › Destinations: every destination gone, their tokens and
        passwords with them, as on a new install; a printer with nothing
        left to send to has its notifications off. Works with no printer
        (Reset everything removes them first)."""
        try:
            # All at once, before anything is waited for: one added while
            # the printers below are saved stays
            shared = cfgmod.DestinationStore(self.data_dir)
            gone = {d["id"] for d in shared.load()}
            # (also the ones in the file that couldn't be loaded)
            shared.save([], forget=True)
            self._dests_gone(gone)
            # (by their files: one that hasn't connected yet too)
            await self._off_without_dests()
            from ..component import drop_copies
            for st in [shared] + [p.component.store
                                  for p in self.printers.values()]:
                if st is not None:
                    drop_copies(st)
        except Exception as e:
            return web.json_response({"error": {"message": str(e)}},
                                     status=500)
        return web.json_response({"reset": True})

    # -- long steps, followed by the page --

    def _job(self, coro_fn: Any) -> str:
        jid = secrets.token_hex(8)
        job: Dict[str, Any] = {"lines": [], "done": False, "result": None,
                               "error": ""}
        self.jobs[jid] = job

        async def run() -> None:
            try:
                job["result"] = await coro_fn(job["lines"].append)
            except asyncio.CancelledError:
                # Cancelled from the page (h_job_cancel)
                job["error"] = i18n.t("srv.host.job.cancelled")
                job["lines"].append(job["error"])
            except Exception as e:
                job["error"] = str(e) or type(e).__name__
                job["lines"].append(i18n.t("srv.host.job.failed",
                                           error=job["error"]))
            finally:
                job["done"] = True
                tasks.pop(jid, None)
                # Forgotten after a while
                await asyncio.sleep(600)
                self.jobs.pop(jid, None)
        tasks = self.__dict__.setdefault("_job_tasks", {})
        tasks[jid] = asyncio.ensure_future(run())
        return jid

    async def h_job_cancel(self, request: web.Request) -> web.Response:
        """A job stopped from the page (Download diagnostics › Cancel)."""
        jid = request.match_info["jid"]
        t = self.__dict__.get("_job_tasks", {}).get(jid)
        # (once: a second Cancel cut the wait for the file being written
        # short, and the job read as failed)
        stopping = self.__dict__.setdefault("_jobs_stopping", set())
        if t is not None and not t.done() and jid not in stopping:
            stopping.add(jid)
            t.cancel()
            # ...and the printer's own gathering under it, at its next step
            for p in list(self.printers.values()):
                ep = p.shim.endpoints.get("/server/pushraker/diagnostics")
                handler = ep[1] if isinstance(ep, tuple) else ep
                try:
                    if handler is not None:
                        await handler(Request("POST", {"action": "cancel"}))
                except Exception:
                    pass
        return web.json_response({"ok": True})

    # Download diagnostics (21 Dec): built on disk, in the background, kept
    # DIAG_KEEP in the data folder's diagnostics/ for its link (the page,
    # and the Diagnostics ready notification), then deleted; one at a time
    DIAG_KEEP = 24 * 3600

    def _private_words(self) -> List[str]:
        """What is private in this install's own settings (every
        printer's destinations, accounts, addresses and codes): removed
        from its log and summary wherever it is."""
        out = scrubmod.settings_literals(
            {"printer_url": f"http://{self.conf.get('address') or ''}"})
        try:
            # (the destinations every printer shares, as they are stored:
            # with no printer reached yet, no printer has them)
            out += scrubmod.settings_literals({
                "destinations": cfgmod.DestinationStore(
                    self.data_dir).load()})
        except Exception:
            pass
        for p in list(self.printers.values()):
            conf = p.conf if isinstance(p.conf, dict) else {}
            comp = getattr(p, "component", None)
            out += scrubmod.settings_literals(
                getattr(comp, "settings", None)
                or self._stored_settings(comp))
            out += scrubmod.settings_literals(
                {"printer_url": conf.get("url")})
            # (a login is somebody's word: a short one only by itself)
            login = conf.get("username")
            if scrubmod.is_name(login):
                out.append(scrubmod.Word(login))
            out += [str(conf[k]) for k in (
                "api_key", "password", "access_code", "serial")
                if len(str(conf.get(k) or "")) >= 5
                and scrubmod.is_name(conf[k])]
            # Another printer that answered at this one's address: what
            # it was told apart by (its serial number is in the log)
            known = [conf.get("other_told"), conf.get("identity"),
                     getattr(getattr(p, "identity", None), "other", None)]
            while known:
                v = known.pop()
                if isinstance(v, dict):
                    known += list(v.values())
                elif isinstance(v, (list, tuple)):
                    known += list(v)
                elif isinstance(v, str) and len(v) >= 8 and \
                        scrubmod.is_name(v):
                    out.append(v)
        return out

    @staticmethod
    def _stored_settings(comp: Any) -> Optional[Dict[str, Any]]:
        """A printer's settings as its files have them: one that hasn't
        answered since Pushraker started has none loaded yet, and its log
        lines of earlier runs name its topic and channels all the same.
        Only read (a store of its own: nothing of the printer's changes)."""
        store = getattr(comp, "store", None)
        try:
            return cfgmod.Store(
                os.path.dirname(store.settings_path),
                os.path.dirname(store.secrets_path),
                name=store.default_name).load()
        except Exception:
            return None

    def _diag_dir(self) -> str:
        d = os.path.join(self.data_dir, "diagnostics")
        os.makedirs(d, exist_ok=True)
        return d

    def diag_info(self) -> Optional[Dict[str, Any]]:
        """The finished download: name, size, url (as a phone reaches it,
        "" until the Pushraker address is set), path (this page's own
        link), until (Unix time); None when there's none."""
        f = self.__dict__.get("_diag_file")
        if f and not os.path.isfile(f["path"]):
            self._diag_file = f = None
        if not f:
            return None
        import urllib.parse as up
        path = "/api/diagnostics/file/" + up.quote(f["name"])
        addr = str(self.conf.get("address") or "")
        port = int(self.conf.get("public_port") or self.conf.get("port")
                   or PORT)
        return {"name": f["name"], "size": f["size"], "path": path,
                # (sent to the Pushraker team: its code; whether there
                # is anywhere to send it)
                "code": f.get("code") or "",
                "can_send": diagsend.available(),
                # (a send under way or failed: its percent, why)
                "upload": f["up"].info() if f.get("up") else None,
                # (what Open a GitHub issue fills in from this install)
                "issue": self._issue_fields(),
                "url": f"http://{netloc(addr)}:{port}{path}"
                if addr else "",
                "until": f["made"] + self.DIAG_KEEP}

    def _diag_adopt(self, path: str) -> None:
        """This file is the finished download, kept until DIAG_KEEP after
        it was made."""
        try:
            made, size = os.path.getmtime(path), os.path.getsize(path)
        except OSError:
            return
        self._diag_file = {"path": path, "name": os.path.basename(path),
                           "size": size, "made": made,
                           # (sent before a restart: still known)
                           "code": diagsend.was_sent(path)}
        t = self.__dict__.get("_diag_timer")
        if t is not None:
            t.cancel()
        left = made + self.DIAG_KEEP - time.time()
        if left <= 0:
            self._diag_drop()
            return
        try:
            self._diag_timer = asyncio.get_running_loop().call_later(
                left, self._diag_drop)
        except RuntimeError:
            self._diag_timer = None

    def _diag_drop(self) -> None:
        """The finished download deleted (Delete, its 24 hours up, a new
        one replacing it)."""
        t = self.__dict__.get("_diag_timer")
        if t is not None:
            t.cancel()
        self._diag_timer = None
        f, self._diag_file = self.__dict__.get("_diag_file"), None
        if f:
            if f.get("up"):
                f["up"].stop()
            diagsend.forget_sent(f["path"])
            try:
                os.remove(f["path"])
            except OSError:
                pass

    def _diag_find(self) -> None:
        """At start: a download from before a restart kept for the rest of
        its 24 hours; older ones, and one cut short, deleted."""
        try:
            d = self._diag_dir()
            names = os.listdir(d)
        except OSError:
            return
        done = sorted((n for n in names if n.endswith(".zip")),
                      key=lambda n: os.path.getmtime(os.path.join(d, n)))
        keep = done[-1] if done else ""
        for n in names:
            if n not in (keep, keep + diagsend.SENT):
                try:
                    os.remove(os.path.join(d, n))
                except OSError:
                    pass
        if done:
            self._diag_adopt(os.path.join(d, done[-1]))

    def _local_now(self, first: Any = ()) -> datetime.datetime:
        """Now, in the time zone the printers' settings use (`first`'s
        before the others'): a container's own clock is UTC."""
        for p in list(first) + list(self.printers.values()):
            tz = getattr(getattr(p, "component", None), "tz", None)
            if tz is not None:
                return datetime.datetime.now(tz)
        return datetime.datetime.now()

    async def h_diagnostics(self, request: web.Request) -> web.Response:
        """Pushraker › About › Download diagnostics, standalone: every
        printer's diagnostics (each made by that printer's own pushraker),
        one .zip per printer inside one .zip, so a printer's can be
        deleted before sharing; plus this install's own summary. A job,
        built on disk a piece at a time: the page can follow it or be
        closed; when it's done the file is kept 24 hours and its link
        sent (Diagnostics ready)."""
        import zipfile
        # One printer, or all of them (pushraker's own log either way)
        try:
            body = await request.json()
        except Exception:
            body = {}
        # "-": no printer, Pushraker's own summary and log only
        only = str((body or {}).get("printer") or "")
        # With each printer's notification history and photos: asked for
        history = bool((body or {}).get("history"))
        printers = [p for p in self.printers.values()
                    if only != "-" and (not only or p.id == only)]
        # Overall percent across the printers, and the current printer's
        # stage ("gathering", then "anonymizing")
        try:
            diskroom.need()
        except diskroom.Full as e:
            return web.json_response({"error": {"message": str(e)}},
                                     status=507)
        # (the printers take the first 85%, this install's own memory
        # report and log the rest: all of it when no printer is asked for)
        prog: Dict[str, Any] = {"done": 0, "total": 100,
                                "stage": "gathering", "failed": [],
                                "share": 85 if printers else 0}

        async def run(say: Any) -> Any:
            folder = self._diag_dir()
            stamp = self._local_now(printers).strftime("%Y%m%d-%H%M")
            name = f"pushraker-diagnostics-{stamp}.zip"
            part = os.path.join(folder, name + ".part")
            tmp = tempfile.mkdtemp(prefix="pushraker-diag-")
            summary: Dict[str, Any] = {
                "pushraker": __version__, "standalone": True,
                "docker": in_docker(),
                "extensions": sorted(
                    e for e in list(extensions.REGISTRY.catalog)
                    + list(extensions.REGISTRY.third_party())
                    if extensions.REGISTRY.installed(e)),
                "printers": []}
            used = set()
            loop = asyncio.get_running_loop()
            try:
                with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED,
                                     compresslevel=1) as z:
                    for i, p in enumerate(printers):
                        await self._diag_printer(z, p, i, len(printers),
                                                 tmp, used, summary, prog,
                                                 say, history)
                    # What this install's memory is used for (every
                    # printer's Pushraker in it)
                    say("memory")
                    share = prog["share"]
                    # (the last printer's own percentage goes: the
                    # page shows it in place of the whole)
                    prog.pop("percent", None)
                    prog.update(stage="gathering", printer="",
                                done=share + (100 - share) // 10)
                    from .. import memstat
                    try:
                        mem = await loop.run_in_executor(
                            None, memstat.census,
                            memstat.components_of(self.printers.values()),
                            40, asyncio.all_tasks())
                    except Exception as e:
                        mem = {"error": str(e)}
                    z.writestr("memory.json", json.dumps(mem, indent=1,
                                                          default=str))
                    z.writestr("pushraker.json", json.dumps(
                        scrubmod.scrub_data(summary, self._private_words()),
                        indent=2))
                    # This install's own log, last: it holds how this
                    # download went (a printer offline, a failure); off
                    # the event loop, a piece at a time
                    say("pushraker's own log")
                    base = prog["done"]

                    stop = threading.Event()

                    def moved(done: int, total: int) -> None:
                        # (from another thread: plain numbers only)
                        if stop.is_set():
                            raise _Stopped()
                        prog["stage"] = "anonymizing"
                        prog["done"] = base + int(
                            (99 - base) * done / max(1, total))
                    writing = loop.run_in_executor(
                        None, lambda: hostlog.write_to(z, moved=moved))
                    try:
                        await asyncio.shield(writing)
                    except asyncio.CancelledError:
                        # Cancelled: the thread stops at its next piece,
                        # and the .zip closes only once it has (closing
                        # under it raised, and the job read as failed)
                        stop.set()
                        try:
                            await writing
                        except BaseException:
                            pass
                        raise
            except BaseException:
                try:
                    os.remove(part)
                except OSError:
                    pass
                raise
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            final = os.path.join(folder, name)
            try:
                # Its identifier: in the file and in its name (what a
                # GitHub issue is matched to, if it's sent to the team)
                final = os.path.join(folder, diagsend.named(
                    name, await loop.run_in_executor(
                        None, diagsend.stamp, part)))
            except Exception as e:
                logging.info("[pushraker] diagnostics: no identifier (%s)",
                             e)
            except BaseException:
                # Cancelled: the download before it stays
                try:
                    os.remove(part)
                except OSError:
                    pass
                raise
            self._diag_drop()
            os.replace(part, final)
            self._diag_adopt(final)
            # What the printers' zips used goes back to the system
            await loop.run_in_executor(None, resources.trim)
            info = self.diag_info()
            await self._diag_notify(info)
            return info
        # One at a time: a second request (another tab, a double click)
        # follows the one already running instead of gathering it all
        # again (each printer's Pushraker refuses a second meanwhile, so it
        # came out as \"failed: Diagnostics are already being gathered\")
        running, was = self.__dict__.get("_diag_job") or ("", "")
        if running and running in self.__dict__.get("_jobs_stopping", ()):
            # Cancelled, still stopping (a piece of the log, a printer's
            # file being stored): waited for, then a new one starts
            # (until the job says it's done: its task lives on, to keep
            # the result for a while)
            for _ in range(240):
                if running not in self.jobs or self.jobs[running]["done"]:
                    break
                await asyncio.sleep(0.5)
            # (another request may have started one meanwhile)
            running, was = self.__dict__.get("_diag_job") or ("", "")
        if running and running in self.jobs \
                and not self.jobs[running]["done"]:
            if was == only:
                return web.json_response({"job": running})
            return web.json_response({"error": {
                "message": i18n.t("srv.host.diag.busy")}}, status=409)
        # (a new one replaces the last when it's ready, not as it starts:
        # cancelled, the one that was there stays for its 24 hours)
        jid = self._job(run)
        self.jobs[jid]["progress"] = prog
        self._diag_job = (jid, only)
        return web.json_response({"job": jid})

    async def _diag_printer(self, z: Any, p: Any, i: int, n: int, tmp: str,
                            used: Set[str], summary: Dict[str, Any],
                            prog: Dict[str, Any], say: Any,
                            history: bool = False) -> None:
        """One printer's diagnostics, made by its own Pushraker into a file,
        then stored in the download as <its name>.zip (already
        compressed); or why not, as a .txt."""
        import zipfile
        name = p.display_name()
        safe = re.sub(r"[^\w .-]+", "_", name).strip() or p.id
        while safe in used:
            safe += "_"
        used.add(safe)
        entry = {"name": name, "file": "", "connected":
                 bool(getattr(p.client, "connected", None) and
                      p.client.connected.is_set()),
                 "connector": p.conf.get("connector") or
                 p.conf.get("connection") or CONNECTOR}
        say(f"{name}: gathering…")
        prog.update(printer=name, stage="gathering", percent=0)
        comp = getattr(p, "component", None)
        if comp is None or not entry["connected"]:
            # Offline: said, logged (in pushraker.log, gathered last), and
            # the others still gathered
            entry["error"] = "offline" if comp is not None else "not running"
            err = p.client.last_error if comp is not None else ""
            say(f"{name}: {entry['error']}, not gathered"
                + (f" ({err})" if err else ""))
            # (the page's red line; the file itself stays English)
            prog["failed"].append(i18n.t(
                "srv.host.diag.failed", name=name,
                error=err or (i18n.t("srv.host.diag.offline")
                              if comp is not None else
                              i18n.t("srv.host.diag.stopped"))))
            log.warning("[pushraker] diagnostics: %s: %s, not gathered%s",
                        name, entry["error"], f" ({err})" if err else "")
            z.writestr(safe + " - not gathered.txt",
                       f"{name}: " + scrubmod.scrub_text(
                           f"{entry['error']}"
                           + (f" ({err})" if err else ""),
                           self._private_words()) + "\n")
            summary["printers"].append(entry)
            prog["done"] = int((i + 1) * prog["share"] / max(1, n))
            return

        async def watch() -> None:
            while True:
                await asyncio.sleep(0.7)
                pct = int(getattr(comp, "_diag_percent", 0) or 0)
                stage = str(getattr(comp, "_diag_stage", "") or "gathering")
                # Each printer: gathering is its first half, anonymizing
                # its second
                part = pct / 200. + (.5 if stage == "anonymizing" else 0.)
                prog.update(stage=stage, percent=pct, printer=name,
                            done=int((i + part) * prog["share"]
                                     / max(1, n)))
        w = asyncio.ensure_future(watch())
        inner = os.path.join(tmp, f"printer{i}.zip")
        try:
            # bundled: pushraker's own log goes in once, at the end
            await comp.diag_to_file(inner, "", True, history)
            size = os.path.getsize(inner)
            # (waited for even when cancelled: the .zip can't be closed
            # under a write, and the job then read as failed)
            storing = asyncio.get_running_loop().run_in_executor(
                None, lambda: z.write(inner, safe + ".zip",
                                      compress_type=zipfile.ZIP_STORED))
            try:
                await asyncio.shield(storing)
            except asyncio.CancelledError:
                try:
                    await storing
                except BaseException:
                    pass
                raise
            entry["file"] = safe + ".zip"
            say(f"{name}: {size / 1048576:.1f} MB")
        except Exception as e:
            entry["error"] = str(getattr(e, "message", "") or e) \
                or type(e).__name__
            z.writestr(safe + " - failed.txt",
                       f"{name}: diagnostics failed: " + scrubmod.scrub_text(
                           str(entry["error"]), self._private_words()) + "\n")
            say(f"{name}: failed: {entry['error']}")
            prog["failed"].append(i18n.t("srv.host.diag.failed", name=name,
                                         error=entry["error"]))
            log.warning("[pushraker] diagnostics: %s: failed: %s", name,
                        entry["error"])
        finally:
            w.cancel()
            try:
                os.remove(inner)
            except OSError:
                pass
        summary["printers"].append(entry)
        prog["done"] = int((i + 1) * prog["share"] / max(1, n))

    async def _diag_notify(self, info: Optional[Dict[str, Any]]) -> None:
        """Diagnostics ready, sent once for the install (by the first
        printer that sends it: system notifications go through a
        printer's)."""
        for p in sorted(self.printers.values(),
                        key=lambda x: x.display_name().lower()):
            comp = getattr(p, "component", None)
            if comp is None:
                continue
            try:
                # (one with its notifications off, or not connected since
                # Pushraker started, doesn't send it: the next one does)
                if await comp.diagnostics_ready(
                        info, (info or {}).get("url") or ""):
                    return
            except Exception as e:
                log.info("[pushraker] diagnostics ready: %s", e)

    async def h_diagnostics_info(self, request: web.Request
                                 ) -> web.Response:
        """GET: the finished download (or null); DELETE: it, now."""
        if request.method == "DELETE":
            self._diag_drop()
        # (job: one being gathered now, whoever started it: any tab
        # follows it and can cancel it)
        running, _ = self.__dict__.get("_diag_job") or ("", "")
        if not (running and running in self.jobs
                and not self.jobs[running]["done"]) or \
                running in self.__dict__.get("_jobs_stopping", ()):
            # (none, or one being cancelled: nothing to follow)
            running = ""
        return web.json_response({"file": self.diag_info(), "job": running})

    async def h_diagnostics_send(self, request: web.Request
                                 ) -> web.Response:
        """Send to Pushraker team: the finished download uploaded to the
        project's relay because the button was pressed; its code back."""
        f = self.__dict__.get("_diag_file")
        if not f or not os.path.isfile(f["path"]):
            return web.json_response({"error": {
                "message": i18n.t("srv.host.send.none")}}, status=404)
        if f.get("code"):
            return web.json_response({"code": f["code"]})
        if not diagsend.available():
            return web.json_response({"error": {
                "message": i18n.t("srv.host.send.no_relay")}}, status=502)
        up = f.setdefault("up", diagsend.Upload())
        if not up.running:
            # In the background: the page follows its percent
            # (/api/diagnostics/info) and can stop it (DELETE here)
            up.begin()
            asyncio.ensure_future(self._diag_upload(f, up))
        return web.json_response({"started": True})

    async def _diag_upload(self, f: Dict[str, Any], up: Any) -> None:
        got = await lowprio.run(up.run, f["path"])
        if got:
            f["code"] = got["code"]
            logging.info("[pushraker] diagnostics sent to the Pushraker "
                         "team (%s, %d part(s))", got["code"], got["parts"])
        elif up.error:
            logging.info("[pushraker] diagnostics: %s", up.error)

    def _issue_fields(self) -> Dict[str, str]:
        reg = extensions.REGISTRY

        def versioned(ext_id: str) -> str:
            man = reg.manifest(ext_id) or {}
            return f"{ext_id} {man.get('version') or ''}".strip()
        ids = sorted(e for e in list(reg.catalog) + list(reg.third_party())
                     if reg.installed(e))
        return diagsend.issue_fields(
            diagsend.IN_DOCKER if in_docker() else diagsend.NOT_DOCKER,
            [{"model": p.model(), "harness": versioned(p.harness())
              if p.harness() != "generic" else "generic",
              "connector": p.connector_name()}
             for p in sorted(self.printers.values(),
                             key=lambda x: str(x.model()))],
            [((reg.manifest(e) or {}).get("name") or e,
              (reg.manifest(e) or {}).get("version") or "")
             for e in dict.fromkeys(ids)])

    async def h_diagnostics_send_stop(self, request: web.Request
                                      ) -> web.Response:
        up = (self.__dict__.get("_diag_file") or {}).get("up")
        if up is not None:
            up.stop()
        return web.json_response({"cancelled": up is not None})

    async def h_diagnostics_file(self, request: web.Request
                                 ) -> web.StreamResponse:
        """The finished download, from disk (its link, for 24 hours); or an
        older page's job's file."""
        f = self.__dict__.get("_diag_file")
        want = request.match_info.get("name") or ""
        if not want:
            # /api/diagnostics/<job>: an older page fetching its job's file
            job = self.jobs.get(request.match_info.get("jid", ""))
            res = job.get("result") if job else None
            want = str((res or {}).get("name") or "") \
                if isinstance(res, dict) else ""
        if not f or not want or f["name"] != want \
                or not os.path.isfile(f["path"]):
            raise web.HTTPNotFound()
        return web.FileResponse(f["path"], headers={
            "Content-Type": "application/zip",
            "Content-Disposition": f'attachment; filename="{f["name"]}"'})

    async def h_job(self, request: web.Request) -> web.Response:
        job = self.jobs.get(request.match_info["jid"])
        if job is None:
            raise web.HTTPNotFound()
        res = job.get("result")
        if isinstance(res, dict) and isinstance(res.get("data"), bytes):
            # A file (diagnostics): its size here, the bytes from its own URL
            job = dict(job, result={"name": res.get("name"),
                                    "size": len(res["data"])})
        return web.json_response(job, dumps=_dumps)

    async def _auth_headers(self, body: Dict[str, Any]) -> Dict[str, str]:
        """A connection test's login: an API key, or a user's token."""
        key = addresses.seen(body.get("api_key"))
        if key and not re.fullmatch(self.LOGINS["key"][1], key):
            # (letters no key has: Moonraker's answer to one says nothing)
            raise ValueError(i18n.t("srv.host.add.key.wrong"))
        user = str(body.get("username") or "").strip()
        if user and body.get("kind") != "marlin":
            urls = scan.base_urls(str(body.get("address") or ""))
            mr = await asyncio.get_event_loop().run_in_executor(
                lowprio.POOL, connector)
            for base in urls:
                c = mr.MoonrakerClient(base, "", self.session, user,
                                       str(body.get("password") or ""))
                try:
                    await c.login()
                    return c.headers()
                except mr.RpcError as e:
                    if e.code in (400, 401, 403):
                        raise ValueError(i18n.t(
                            "srv.host.add.login.wrong")) from None
                except Exception:
                    continue
            return {}
        return {"X-Api-Key": key} if key else {}

    @staticmethod
    def bambu_plugins(serial: str, harness: str = "") -> List[Dict[str, Any]]:
        """The plugins adding a Bambu Lab printer asks about: those for
        the hardware its model's harness says every one has."""
        reg = extensions.REGISTRY
        hid = str(scan.bambu_identify(serial.strip().upper())
                  .get("harness") or "") or harness
        man = (reg.manifest(hid) or {}) if hid else {}
        return reg.suggestions(
            [str(x) for x in man.get("hardware") or []], False)

    async def h_probe(self, request: web.Request) -> web.Response:
        """The add-printer form's Test: what answers at that address, its
        model and the harness that fits, or what's wrong."""
        body = await request.json()
        if body.get("kind") == "bambu":
            # A Bambu Lab printer isn't read before it's added: what its
            # model always has (an RTSP camera: the FFmpeg plugin), from
            # its own harness, whichever harness was chosen for it
            return web.json_response({
                "found": True, "kind": "bambu",
                "plugins": self.bambu_plugins(
                    str(body.get("serial") or ""),
                    str(body.get("harness") or ""))})
        address = scan.bare(body.get("address"))
        if not scan.is_ip_address(address):
            return web.json_response({"found": False, "error_kind": "not_ip",
                                      "error": i18n.t("srv.host.add.ip")})
        why = scan.no_web_address(address)
        if why:
            return web.json_response({"found": False, "error_kind": "serial",
                                      "error": why})
        try:
            headers = await self._auth_headers(body)
        except ValueError as e:
            return web.json_response({"found": True, "login": True,
                                      "error_kind": "login",
                                      "error": str(e)})
        r = await scan.probe(self.session, address, headers,
                             str(body.get("kind") or ""))
        if r.get("kind") == "prusa":
            # PrusaLink: whether the password typed for it is right
            word = str(body.get("prusa_password") or "").strip()
            if word:
                r = await scan.probe_prusa(self.session, address,
                                           password=word)
                if r.get("key_ok") is False:
                    r["error"] = i18n.t("srv.host.add.prusa.password")
            return web.json_response(r)
        if not r.get("found") and in_docker() and scan.loopback(address):
            # (its own 127.0.0.1 is the container)
            r["error"] = i18n.t("srv.host.probe.docker")
        elif not r.get("found") and body.get("kind") == "marlin":
            r["error"] = i18n.t("srv.host.add.octoprint.none")
        if r.get("kind") == "marlin":
            # OctoPrint: whether the API key typed is right
            if r.get("key_ok") is False:
                r["error"] = i18n.t("srv.host.add.octoprint.key")
            return web.json_response(r)
        if body.get("kind") == "marlin":
            headers = {}        # (OctoPrint's key: not for what is there)
        if r.get("login") and headers:
            r["error"] = i18n.t("srv.host.add.key.wrong")
        if r.get("found") and not r.get("login") and r.get("url"):
            # Onboarding asks before the printer is added: whether its
            # screen has HelixScreen (the plugins: probe's "plugins")
            # (only when no Pushraker's settings are there yet: the
            # printer's own Pushraker, another install's, or by hand)
            r["helixscreen"] = await scan.has_folder(
                self.session, r["url"], "config/helixscreen", headers) \
                and not await scan.has_folder(
                    self.session, r["url"],
                    "config/helixscreen/plugins/pushraker", headers)
            # Its macros already there (paxx's U1 firmware): not asked
            r["macros_present"] = await scan.macros_present(
                self.session, r["url"], headers)
        return web.json_response(r)

    async def h_scan(self, request: web.Request) -> web.Response:
        body = await request.json()
        network = str(body.get("network") or "").strip() or \
            await self._network(request)
        if not network:
            return web.json_response({"error": {"message": i18n.t(
                "srv.host.scan.no_network")}}, status=400)
        try:
            scan.check_network(network)
        except ValueError as e:
            return web.json_response({"error": {"message": str(e)}},
                                     status=400)
        prog: Dict[str, int] = {"done": 0, "total": 0}

        async def run(_say: Any) -> Any:
            try:
                found = await scan.scan(self.session, network, progress=prog)
            finally:
                resources.trim_aside(collect=True)
            for f in found:
                f["added"] = any(scan.same_printer(f, p.conf)
                                 for p in self.printers.values())
            return found
        jid = self._job(run)
        # Read by the page while the scan runs: its progress bar
        self.jobs[jid]["progress"] = prog
        return web.json_response({"job": jid})

    def _check_new(self, body: Dict[str, Any]) -> Optional[str]:
        for key in ("access_code", "serial"):
            # (full-width digits, and what a copy brings along unseen)
            if body.get(key):
                body[key] = unicodedata.normalize(
                    "NFKC", addresses.seen(body[key]))
        if body.get("api_key"):
            body["api_key"] = addresses.seen(body["api_key"])
        name = cfgmod.clean_name(body.get("name"))
        address = scan.bare(body.get("address") or body.get("url"))
        if not name or not scan.is_ip_address(address):
            return i18n.t("srv.host.add.need")
        why = scan.no_web_address(address)
        if why:
            return why
        if body.get("kind") == "bambu":
            serial = str(body.get("serial") or "").strip()
            code = str(body.get("access_code") or "").strip()
            if not re.fullmatch(r"[0-9A-Za-z]{8,20}", serial):
                return i18n.t("srv.host.add.serial")
            if not re.fullmatch(r"\S{4,16}", code):
                return i18n.t("srv.host.add.code")
        if body.get("kind") == "elegoo" and (
                body.get("way") == "cc2" or body.get("access_code")) and \
                not re.fullmatch(r"\S{4,64}", str(
                    body.get("access_code") or "").strip()):
            return i18n.t("srv.host.add.code")
        if body.get("kind") == "marlin":
            if body.get("way") not in (None, "", "octoprint"):
                # (a backup of a test version's printer)
                return i18n.t("srv.host.add.octoprint.only")
            if not re.fullmatch(r"[\x21-\x7e]{8,200}", str(
                    body.get("api_key") or "").strip()):
                return i18n.t("srv.host.add.octoprint.need")
        if not body.get("kind") and body.get("api_key") and \
                not re.fullmatch(self.LOGINS["key"][1],
                                 addresses.seen(body.get("api_key"))):
            return i18n.t("srv.host.add.key.wrong")
        if body.get("kind") == "prusa" and not re.fullmatch(
                r"\S{1,64}", str(body.get("prusa_password") or "").strip()):
            return i18n.t("srv.host.add.prusa.need")
        return None

    async def _add_elegoo(self, body: Dict[str, Any], say: Any) -> Printer:
        """An Elegoo Centauri printer: what answers at its address says
        which of the two protocols it talks, its model and its serial
        number. One that doesn't answer now (switched off): as the harness
        chosen for it says, or by whether it has an access code."""
        address = str(body.get("address") or "").strip()
        code = str(body.get("access_code") or "").strip()
        chosen = str(body.get("harness") or "")
        say(i18n.t("srv.host.add.looking", address=address))
        r = await scan.probe_elegoo(self.session, address)
        way = str(r.get("way") or body.get("way") or (
            "cc2" if code or chosen == "elegoo_centauri2" else "sdcp"))
        if way == "cc2" and not code:
            raise RuntimeError(i18n.t("srv.host.add.code"))
        if r.get("found"):
            say(i18n.t("srv.host.add.found", model=r["model"],
                       address=address))
        await self.ensure_connector(say, "elegoo")
        await self.ensure_connector(say)
        reg = extensions.REGISTRY
        harness = chosen or str(r.get("harness") or "") or str(
            body.get("found_harness") or "")
        if harness and harness in reg.catalog and \
                not reg.installed(harness):
            say(i18n.t("srv.host.add.harness", name=harness,
                       size=download_size(harness)))
            lines: List[str] = []
            await asyncio.get_event_loop().run_in_executor(
                lowprio.POOL, reg.install, harness, lines)
        say(harness_line(harness, "elegoo"))
        host = (scan.split_address(address) or (address, None))[0]
        p = await self.add_printer(
            str(body.get("name") or ""),
            ("elegoo2://" if way == "cc2" else "elegoo://")
            + (f"[{host}]" if ":" in host else host), "",
            str(r.get("serial") or body.get("serial") or ""),
            code if way == "cc2" else "", harness=chosen, kind="elegoo")
        say(i18n.t("srv.host.add.added", name=p.conf["name"]))
        try:
            await asyncio.wait_for(p.client.connected.wait(), 40)
            say(i18n.t("srv.host.add.connected"))
        except asyncio.TimeoutError:
            say(i18n.t("srv.host.add.waiting", error=p.client.last_error
                       or i18n.t("srv.host.add.trying")))
        return p

    async def _add_marlin(self, body: Dict[str, Any], say: Any) -> Printer:
        """A Marlin printer: OctoPrint's address and an API key, both tried
        first."""
        address = scan.bare(body.get("address"))
        key = str(body.get("api_key") or "").strip()
        say(i18n.t("srv.host.add.looking", address=address))
        r = await scan.probe_octoprint(self.session, address,
                                       {"X-Api-Key": key})
        if not r.get("found"):
            raise RuntimeError(i18n.t(
                "srv.host.probe.docker" if in_docker() and
                scan.loopback(address) else
                "srv.host.add.octoprint.none"))
        if r.get("key_ok") is False:
            raise RuntimeError(i18n.t("srv.host.add.octoprint.key"))
        await self.ensure_connector(say)
        await self.ensure_connector(say, "marlin")
        reg = extensions.REGISTRY
        chosen = str(body.get("harness") or "")
        harness = chosen or scan.MARLIN_HARNESS
        if harness in reg.catalog and not reg.installed(harness):
            say(i18n.t("srv.host.add.harness", name=harness,
                       size=download_size(harness)))
            lines: List[str] = []
            await asyncio.get_event_loop().run_in_executor(
                lowprio.POOL, reg.install, harness, lines)
        say(harness_line(harness, "marlin"))
        p = await self.add_printer(
            str(body.get("name") or ""), r["url"], key, kind="marlin",
            harness=chosen if chosen != scan.MARLIN_HARNESS else "")
        say(i18n.t("srv.host.add.added", name=p.conf["name"]))
        try:
            await asyncio.wait_for(self._answered(p), 30)
            say(i18n.t("srv.host.add.connected"))
        except asyncio.TimeoutError:
            say(i18n.t("srv.host.add.waiting", error=p.client.last_error
                       or i18n.t("srv.host.add.trying")))
        return p

    async def _add_prusa(self, body: Dict[str, Any], say: Any) -> Printer:
        """A Prusa printer: its address and PrusaLink's password, both tried
        first. Firmware before 6.5 doesn't say which model it is: then as
        the harness chosen for it says."""
        address = scan.bare(body.get("address"))
        word = str(body.get("prusa_password") or "").strip()
        say(i18n.t("srv.host.add.looking", address=address))
        r = await scan.probe_prusa(self.session, address, password=word)
        if not r.get("found"):
            raise RuntimeError(i18n.t("srv.host.add.prusa.none"))
        if r.get("key_ok") is False:
            raise RuntimeError(i18n.t("srv.host.add.prusa.password"))
        if r.get("model"):
            say(i18n.t("srv.host.add.found", model=r["model"],
                       address=address))
        await self.ensure_connector(say)
        await self.ensure_connector(say, "prusa")
        reg = extensions.REGISTRY
        chosen, found = str(body.get("harness") or ""), r.get("harness") or ""
        harness = chosen or found
        if harness in reg.catalog and not reg.installed(harness):
            say(i18n.t("srv.host.add.harness", name=harness,
                       size=download_size(harness)))
            lines: List[str] = []
            await asyncio.get_event_loop().run_in_executor(
                lowprio.POOL, reg.install, harness, lines)
        say(harness_line(harness, "prusa"))
        p = await self.add_printer(
            str(body.get("name") or ""), r["url"], "", r.get("serial") or "",
            word, harness=chosen if chosen != found else "", kind="prusa")
        say(i18n.t("srv.host.add.added", name=p.conf["name"]))
        try:
            await asyncio.wait_for(self._answered(p), 30)
            say(i18n.t("srv.host.add.connected"))
        except asyncio.TimeoutError:
            say(i18n.t("srv.host.add.waiting", error=p.client.last_error
                       or i18n.t("srv.host.add.trying")))
        return p

    async def _add_bambu(self, body: Dict[str, Any], say: Any) -> Printer:
        """A Bambu Lab printer: its address, serial number and access code
        (no probe first: the connection itself is the test)."""
        name = str(body.get("name") or "").strip()
        address = str(body.get("address") or "").strip()
        serial = str(body.get("serial") or "").strip().upper()
        code = str(body.get("access_code") or "").strip()
        await self.ensure_connector(say, "bambu")
        await self.ensure_connector(say)
        # Its harness, by the model the serial number names (the printer
        # would find it too, but here it shows in the console)
        reg = extensions.REGISTRY
        chosen = str(body.get("harness") or "")
        # (every model the serial number names, not the A1 alone: an X1
        # was told it had no harness yet. A model known only by what it
        # announced comes with its harness already chosen)
        harness = chosen or str(scan.bambu_identify(serial)
                                .get("harness") or "") \
            or str(body.get("found_harness") or "")
        if harness == "bambu":
            say(i18n.t("srv.host.add.generic"))
        elif harness and harness in reg.catalog and \
                not reg.installed(harness):
            say(i18n.t("srv.host.add.harness.bambu", name=harness,
                       size=download_size(harness)))
            lines: List[str] = []
            await asyncio.get_event_loop().run_in_executor(
                lowprio.POOL, reg.install, harness, lines)
        elif not harness:
            say(i18n.t("srv.host.add.basics"))
        say(harness_line(harness, "bambu"))
        p = await self.add_printer(name, address, "", serial, code,
                                   harness=chosen, kind="bambu")
        say(i18n.t("srv.host.add.added", name=p.conf["name"]))
        try:
            await asyncio.wait_for(self._answered(p), 30)
            say(i18n.t("srv.host.add.connected"))
        except asyncio.TimeoutError:
            say(i18n.t("srv.host.add.waiting", error=p.client.last_error
                       or i18n.t("srv.host.add.trying")))
        return p

    async def _add_anycubic(self, body: Dict[str, Any], say: Any) -> Printer:
        """An Anycubic printer: its address is all there is to give. Which
        printer it is, and that its LAN mode is on, it says without a
        login."""
        address = str(body.get("address") or "").strip()
        say(i18n.t("srv.host.add.looking", address=address))
        r = await scan.probe_anycubic(self.session, address)
        if not r.get("found") or not r.get("lan"):
            raise RuntimeError(r.get("error")
                               or i18n.t("srv.host.add.nothing"))
        await self.ensure_connector(say, "anycubic")
        await self.ensure_connector(say)
        reg = extensions.REGISTRY
        chosen, found = str(body.get("harness") or ""), r.get("harness") or ""
        harness = chosen or found
        if harness in reg.catalog and not reg.installed(harness):
            say(i18n.t("srv.host.add.harness", name=harness,
                       size=download_size(harness)))
            lines: List[str] = []
            await asyncio.get_event_loop().run_in_executor(
                lowprio.POOL, reg.install, harness, lines)
        say(harness_line(harness, "anycubic"))
        p = await self.add_printer(
            str(body.get("name") or ""), scan.host_of(r["url"]), "",
            r.get("serial") or "", "",
            harness=chosen if chosen != found else "", kind="anycubic")
        say(i18n.t("srv.host.add.added", name=p.conf["name"]))
        try:
            await asyncio.wait_for(self._answered(p), 30)
            say(i18n.t("srv.host.add.connected"))
        except asyncio.TimeoutError:
            say(i18n.t("srv.host.add.waiting", error=p.client.last_error
                       or i18n.t("srv.host.add.trying")))
        return p

    async def _add_one(self, body: Dict[str, Any], say: Any) -> Printer:
        """One printer: what's there, its harness (and what that needs off
        the printer, the Hi's WebRTC library) downloaded, then added."""
        if body.get("kind") == "bambu":
            return await self._add_bambu(body, say)
        if body.get("kind") == "elegoo":
            return await self._add_elegoo(body, say)
        if body.get("kind") == "anycubic":
            return await self._add_anycubic(body, say)
        if body.get("kind") == "marlin":
            return await self._add_marlin(body, say)
        if body.get("kind") == "prusa":
            return await self._add_prusa(body, say)
        name = str(body.get("name") or "").strip()
        address = str(body.get("address") or body.get("url") or "").strip()
        chosen = str(body.get("harness") or "")
        headers = await self._auth_headers(body)
        reg = extensions.REGISTRY
        say(i18n.t("srv.host.add.looking", address=address))
        r = await scan.probe(self.session, address, headers)
        if not r.get("found"):
            raise RuntimeError(r.get("error")
                               or i18n.t("srv.host.add.nothing"))
        if r.get("login") and not headers:
            raise RuntimeError(r.get("error"))
        if r.get("kind") not in (None, "", "moonraker"):
            # (another kind of printer, which has its own way to be added)
            raise RuntimeError(i18n.t("srv.host.probe.other"))
        url = r["url"]
        await self.ensure_connector(say)
        found = r.get("harness") or ""
        if chosen and ((reg.manifest(chosen) or reg.catalog.get(chosen) or {})
                       .get("connector") or CONNECTOR) != CONNECTOR:
            chosen = ""         # (a harness for another kind of printer)
        harness = chosen or found
        if found:
            say(i18n.t("srv.host.add.found",
                       model=r.get("model") or found, address=url))
        else:
            say(i18n.t("srv.host.add.unknown.using", address=url,
                       name=(reg.catalog.get(harness) or {}).get("name")
                       or harness)
                if harness and harness != "moonraker"
                else i18n.t("srv.host.add.unknown", address=url))
        if harness:
            loop = asyncio.get_event_loop()
            if harness in reg.catalog and not reg.installed(harness):
                say(i18n.t("srv.host.add.harness", name=harness,
                           size=download_size(harness)))
                lines: List[str] = []
                await loop.run_in_executor(lowprio.POOL, reg.install,
                                           harness, lines)
                # ("Installed <harness>": the Harness line below says it)
                for line in lines:
                    if not i18n.in_english(line).startswith("Installed "):
                        say(line)
            lines = []
            await loop.run_in_executor(
                lowprio.POOL,
                lambda: reg.requirements_for(harness, lines, True))
            for line in lines:
                say(line)
        say(harness_line(harness, CONNECTOR))
        p = await self.add_printer(
            name, url, str(body.get("api_key") or ""),
            str(body.get("username") or ""),
            str(body.get("password") or ""),
            chosen if chosen and chosen != found else "")
        say(i18n.t("srv.host.add.added", name=p.conf["name"]))
        try:
            await asyncio.wait_for(p.client.connected.wait(), 10)
            say(i18n.t("srv.host.add.connected"))
        except asyncio.TimeoutError:
            say(i18n.t("srv.host.add.waiting", error=p.client.last_error
                       or i18n.t("srv.host.add.trying")))
        return p

    async def h_add(self, request: web.Request) -> web.Response:
        """One printer added, followed on the page as a job."""
        body = await request.json()
        err = self._check_new(body)
        if err:
            return web.json_response({"error": {"message": err}}, status=400)
        try:
            if body.get("kind") not in OTHER_CONNECTORS:
                await self._auth_headers(body)
        except ValueError as e:
            return web.json_response({"error": {"message": str(e)}},
                                     status=400)

        async def run(say: Any) -> Any:
            return (await self._add_one(body, say)).summary()
        return web.json_response({"job": self._job(run)})

    async def h_apply(self, request: web.Request) -> web.Response:
        """Save & Apply's printers: each added in turn (and its macros
        installed, where the user said yes), one console, then a report:
        [{"name", "ok", "error", "macros"}]."""
        body = await request.json()
        todo = body.get("printers") or []

        async def run(say: Any) -> Any:
            report = []
            for b in todo:
                name = str(b.get("name") or "").strip()
                if report:
                    say("")            # a blank line between printers
                say(f"— {name} —")
                item = {"name": name, "ok": False, "error": "",
                        "macros": "skipped"}
                try:
                    # (one that can't be added says why itself: the others are)
                    err = self._check_new(b)
                    if err:
                        raise RuntimeError(err)
                    p = await self._add_one(b, say)
                    item["ok"] = True
                    item["id"] = p.id
                except Exception as e:
                    item["error"] = str(e) or type(e).__name__
                    say(i18n.t("srv.host.add.failed", error=item["error"]))
                    report.append(item)
                    continue
                restart = False
                if b.get("macros"):
                    say(i18n.t("srv.host.macros.adding"))
                    try:
                        if not p.client.connected.is_set():
                            raise RuntimeError(i18n.t(
                                "srv.host.macros.offline"))
                        st = await self.macro_status(p)
                        if st["elsewhere"] or (
                                st["current"] and st["included"]
                                and not st["old_include"]):
                            item["macros"] = "present"
                            # (there, but Klipper hasn't got them yet)
                            restart = not st["elsewhere"] and (
                                not st["loaded"] or st["running"] is not None
                                and st["running"] < st["version"])
                            say(i18n.t("srv.host.macros.present"))
                        elif st["file"] and not st["current"]:
                            # Never replaced without being asked: the
                            # General tab offers it
                            item["macros"] = st["compare"]
                            say(i18n.t("srv.host.macros.older")
                                if st["compare"] == "older" else
                                i18n.t("srv.host.macros.newer")
                                if st["compare"] == "newer" else
                                i18n.t("srv.host.macros.different"))
                        else:
                            got = await self.macro_install(p, restart=False)
                            item["macros"] = "installed"
                            restart = True
                            say(i18n.t("srv.host.macros.added"))
                            # (only a printer with no macro for the end
                            # of a print: nothing Pushraker can run before)
                            if "end" in ((got or {}).get("missing") or ()):
                                say(i18n.t("srv.host.macros.call"))
                    except Exception as e:
                        # ("failed: " is a code: the page looks for it)
                        item["macros"] = "failed: " + (str(e) or
                                                       type(e).__name__)
                        say(i18n.t("srv.host.macros.failed",
                                   error=item["macros"][8:]))
                # Onboarding's other answers (asked before it was added)
                await self._onboard(p, b, say, item)
                if restart:
                    # Last: Klipper restarted, the macros in effect
                    try:
                        say(i18n.t("srv.host.klipper.restart")
                            if await macros.restart_if_idle(
                                p.client, p.component.printer)
                            else i18n.t("srv.host.klipper.later"))
                    except Exception as e:
                        say("!! " + i18n.t("srv.host.klipper.failed",
                                           error=e))
                report.append(item)
            return report
        return web.json_response({"job": self._job(run)})

    async def _onboard(self, p: Printer, b: Dict[str, Any], say: Any,
                       item: Dict[str, Any]) -> None:
        """A printer just added: the plugins and HelixScreen the user said
        yes to before it was added (onboarding, docs/design.md), in its
        part of the console. Never anything not asked for."""
        reg = extensions.REGISTRY
        loop = asyncio.get_event_loop()
        item["errors"] = []
        for ext_id in [str(i) for i in b.get("plugins") or []]:
            man = reg.catalog.get(ext_id) or {}
            if man.get("kind") != "plugin" or ext_id == "helixscreen":
                continue
            name = str(man.get("name") or ext_id)
            try:
                if reg.installed(ext_id):
                    self._plugin_on(ext_id, p.id)
                    say(i18n.t("srv.host.onboard.added", plugin=name,
                               printer=p.display_name()))
                    continue
                self._not_printing(ext_id, but=p.id)
                say(i18n.t("srv.host.onboard.download", name=name,
                           size=download_size(ext_id)))
                lines: List[str] = []
                await loop.run_in_executor(lowprio.POOL, reg.install,
                                           ext_id, lines)
                for line in lines:
                    say(line)
                self._plugin_off_everywhere(ext_id, [p.id])
                say(i18n.t("srv.host.onboard.installed", plugin=name,
                           printer=p.display_name()))
            except Exception as e:
                text = i18n.t("srv.host.onboard.failed", name=name, error=e)
                item["errors"].append(text)
                say("!! " + text)
        if b.get("plugins"):
            # The plugins it has now, at once (no Klipper restart); while
            # it prints, once that's over (_repick waits for it)
            if p.component._busy():
                say(i18n.t("srv.host.onboard.printing"))
            try:
                await p.component._repick()
            except Exception as e:
                log.info("[pushraker] %s: plugins: %s", p.display_name(), e)
        if b.get("helixscreen"):
            try:
                if not reg.installed("helixscreen"):
                    # (adding it to the screen installs it first)
                    self._not_printing("helixscreen", but=p.id)
                await p.component._ep_screen(Request("POST",
                                                     {"action": "add"}))
                say(i18n.t("srv.host.onboard.helixscreen"))
            except Exception as e:
                msg = getattr(e, "message", None) or e
                text = i18n.t("srv.host.onboard.helixscreen.failed", error=msg)
                item["errors"].append(text)
                say("!! " + text)

    def _plugin_on(self, ext_id: str, pid: str) -> None:
        """An installed plugin added to one more printer; the others as
        they are."""
        off = dict(self.conf.get("plugins_off") or {})
        off[pid] = [i for i in off.get(pid) or [] if i != ext_id]
        self.conf["plugins_off"] = off
        self.save()

    async def h_port(self, request: web.Request) -> web.Response:
        body = await request.json()
        try:
            port = int(body.get("port"))
        except (TypeError, ValueError):
            port = 0
        if in_docker():
            return web.json_response({"error": {"message": i18n.t(
                "srv.host.port.docker")}}, status=400)
        if self.port_fixed:
            return web.json_response({"error": {"message": i18n.t(
                "srv.host.port.fixed")}}, status=400)
        if not 1024 <= port <= 65535:
            return web.json_response({"error": {"message": i18n.t(
                "srv.host.port.range")}}, status=400)
        if port == int(self.conf.get("port") or PORT):
            return web.json_response({"port": port, "moved": False})
        moved = False
        if self.runner is not None:
            # Open the new port first, so a port in use changes nothing;
            # the old one closes once this answer has gone out
            site = web.TCPSite(self.runner, self.bind, port)
            try:
                await site.start()
            except OSError as e:
                return web.json_response({"error": {"message": i18n.t(
                    "srv.host.port.taken", port=port,
                    error=os.strerror(e.errno) if e.errno
                    else e.strerror)}},
                                         status=400)
            old, self.site, moved = self.site, site, True
            if old is not None:
                async def close() -> None:
                    await asyncio.sleep(3)
                    await old.stop()
                asyncio.ensure_future(close())
        self.conf["port"] = port
        # Not in Docker: browsers reach it on the port it listens on
        self.conf["public_port"] = port
        self.save()
        asyncio.ensure_future(self._relink())
        return web.json_response({"port": port, "moved": moved})

    async def h_removal(self, request: web.Request) -> web.Response:
        """Removing a printer, step by step (the page shows each):
        {action: "check"}: does it answer (at most STEP_TIMEOUT), and what
        pushraker added there; {action: "step", step}: one of those taken
        off, at most STEP_TIMEOUT. Then DELETE with ?unhooked=1."""
        p = self._printer(request)
        body = await request.json()
        action = str(body.get("action") or "")
        if action == "check":
            online, error = True, ""
            if (p.conf.get("connector") or CONNECTOR) != CONNECTOR:
                # No HTTP API (Bambu Lab): its own connection says
                online = p.client.connected.is_set()
                error = "" if online else (p.client.last_error or
                                           i18n.t("srv.host.remove.offline"))
            else:
                try:
                    await asyncio.wait_for(p.client.http_json(
                        "GET", "/server/info"), STEP_TIMEOUT)
                except asyncio.TimeoutError:
                    online = False
                    error = i18n.t("srv.host.remove.timeout")
                except Exception as e:
                    online, error = False, scan.why_text(e)
            return web.json_response({"online": online, "error": error,
                                      "address": scan.address_of(
                                          p.conf["url"]),
                                      "steps": self.added_to(p),
                                      "step_timeout": STEP_TIMEOUT})
        if action == "step":
            try:
                await asyncio.wait_for(
                    self.unhook_step(p, str(body.get("step") or "")),
                    STEP_TIMEOUT)
            except asyncio.TimeoutError:
                return web.json_response({"ok": False, "error": i18n.t(
                    "srv.host.remove.step.timeout",
                    seconds=f"{STEP_TIMEOUT:g}")})
            except Exception as e:
                return web.json_response({"ok": False, "error": str(e)})
            return web.json_response({"ok": True})
        return web.json_response({"error": {"message": "Invalid request"}},
                                 status=400)

    async def h_remove(self, request: web.Request) -> web.Response:
        try:
            gone = await self.remove_printer(
                request.match_info["pid"],
                unhook=request.query.get("unhooked") != "1")
        except KeyError:
            raise web.HTTPNotFound()
        return web.json_response({"removed": True, "harness_removed": gone,
                                  "left": getattr(self, "left_behind", [])})

    async def h_macros(self, request: web.Request) -> web.Response:
        p = self._printer(request)
        try:
            return web.json_response(await macros.page_status(
                p.client, p.component.printer.objects, p.model()))
        except Exception as e:
            return web.json_response({"error": {"message": str(e)}},
                                     status=502)

    async def h_macros_install(self, request: web.Request) -> web.Response:
        p = self._printer(request)
        try:
            return web.json_response(await self.macro_install(p))
        except Exception as e:
            return web.json_response({"error": {"message": str(e)}},
                                     status=502)

    async def h_macros_remove(self, request: web.Request) -> web.Response:
        p = self._printer(request)
        try:
            return web.json_response(await self.macro_remove(p))
        except Exception as e:
            return web.json_response({"error": {"message": str(e)}},
                                     status=502)

    async def h_macros_text(self, request: web.Request) -> web.Response:
        """What installing the macros adds (shown before asking)."""
        with open(extensions.REGISTRY.macro_file(), encoding="utf-8") as f:
            return web.json_response({"macros": f.read(),
                                      "include": INCLUDE})

    def _plugin_off_everywhere(self, ext_id: str,
                               but: Any = ()) -> None:
        """A plugin just installed: on no printer yet (Settings › Install
        puts it on the ones the user picks). but: the printers (by id or
        name) Pushraker offered it for, where it's on from the start."""
        # One for every printer (FFmpeg): never off for any
        if (extensions.REGISTRY.manifest(ext_id) or {}).get("global"):
            return
        on = {str(x) for x in but or ()}
        off = dict(self.conf.get("plugins_off") or {})
        for pid, p in self.printers.items():
            ids = [i for i in off.get(pid) or [] if i != ext_id]
            if pid in on or str(p.display_name()) in on:
                off[pid] = ids
                continue
            off[pid] = ids + [ext_id]
        self.conf["plugins_off"] = off
        self.save()

    def _third_off(self, got: List[str], here: Set[str]) -> None:
        """Third-party extensions just installed (got): a plugin that's new
        is on no printer yet. One that was here already (here) is a new
        version of it, and stays on the printers it's on."""
        reg = extensions.REGISTRY
        for i in got:
            if i not in here and not reg.custom(i) and \
                    (reg.manifest(i) or {}).get("kind") == "plugin":
                self._plugin_off_everywhere(i)

    def printing(self, but: str = "") -> List[str]:
        """The printers that are printing (or paused), by name. One that
        hasn't answered for longer than its Connection lost time isn't
        counted (switched off in mid-print, it would count as printing
        for as long as it is off); in a short drop it still is."""
        busy = []
        for p in self.printers.values():
            if p.id == but:
                continue
            try:
                comp = p.component
                if not comp._busy():
                    continue
                lost = getattr(p.shim, "_lost_at", None)
                if lost is not None and time.time() - lost > \
                        float(comp.reconnect_minutes) * 60.:
                    continue
                busy.append(p.display_name())
            except Exception:
                continue
        return busy

    def _not_printing(self, ext_id: str, but: str = "") -> None:
        """Refused while any printer prints: a plugin change works every
        printer's plugins out again, and what a plugin touches can't be
        judged plugin by plugin (decided 24 Dec). but: a printer
        being added, whose own plugins wait for its print (_repick)."""
        busy = self.printing(but)
        if busy:
            raise RuntimeError(i18n.t("srv.host.plugins.printing", n=len(busy),
                                      printers=", ".join(sorted(busy))))

    async def screens(self) -> Dict[str, Dict[str, Any]]:
        """Each connected printer's HelixScreen: whether it has one, and
        whether Pushraker's screen plugin is on it (for Settings)."""
        live = [p for p in list(self.printers.values())
                if getattr(p.client, "connected", None)
                and p.client.connected.is_set()]

        async def one(p: Any) -> Any:
            try:
                return await asyncio.wait_for(
                    p.component._ep_screen(Request("GET", {})), 5)
            except Exception:
                return None
        got = await asyncio.gather(*(one(p) for p in live))
        return {p.id: g for p, g in zip(live, got) if g is not None}

    def harness_list(self) -> List[Dict[str, Any]]:
        """Pushraker › Plugins and harnesses: every official harness (no
        connector), whether it's here, its version, a newer one. A harness
        comes with its printer and goes with it: only updated from here."""
        reg = extensions.REGISTRY
        ups = {u["id"]: u for u in reg.updates()}
        out = []
        for ext_id, man in reg.catalog.items():
            # What's here only (installed with its printer): not a store
            if man.get("kind") != "harness" or not reg.updatable(man) \
                    or not reg.installed(ext_id):
                continue
            here = True
            # Someone else's version: its own name and version (and ours,
            # which it replaces)
            ours = str(man.get("name") or ext_id)
            man = reg.manifest(ext_id) or man
            out.append({"id": ext_id, "name": man.get("name") or ext_id,
                        "installed": here,
                        "custom": reg.custom(ext_id),
                        "replaces": ours if reg.custom(ext_id) else "",
                        "held": bool(man.get("held")),
                        # The connector it runs on, as the page names it
                        "connector": extensions.CONNECTOR_LABELS.get(
                            str(man.get("connector") or ""), ""),
                        "version": str(man.get("version") or ""),
                        "update": ups.get(ext_id) if here else None,
                        # Its printers, as the add-printer list names
                        # them (firmware in brackets), experimental marked
                        "models": [m for m in man.get("models") or []
                                   if m not in (man.get("experimental")
                                                or [])],
                        "experimental": list(man.get("experimental")
                                             or []),
                        "in_use": sorted(
                            p.display_name() for p in self.printers.values()
                            if p.harness() == ext_id)})
        return sorted(out, key=lambda x: x["name"].lower())

    async def _screens_follow(self, why: str, lines: List[str],
                              pids: Optional[List[str]] = None) -> None:
        """The HelixScreen plugin's part on each connected printer's
        screen, where it was added, follows the plugin: updated or removed
        with it (component.screen_follow). pids: only these printers."""
        for pid, p in sorted(self.printers.items(),
                             key=lambda x: x[1].display_name().lower()):
            if pids is not None and pid not in pids:
                continue
            if not (getattr(p.client, "connected", None)
                    and p.client.connected.is_set()):
                lines.append("!! " + i18n.t("srv.host.px.screen.offline",
                                             name=p.display_name()))
                continue
            await p.component.screen_follow(why, lines)

    def _changed_notes(self, ext_id: str) -> List[Dict[str, str]]:
        """A plugin's own notifications that the user changed, by name, and
        on which printers ("at": "" with only one printer): uninstalling
        the plugin asks about them."""
        at: Dict[str, List[str]] = {}
        for p in self.printers.values():
            for name in p.component.changed_plugin_rows(ext_id):
                at.setdefault(name, []).append(p.display_name())
        return [{"name": name, "at": ", ".join(sorted(ps, key=str.lower))
                 if len(self.printers) > 1 else ""}
                for name, ps in at.items()]

    async def _forget_plugin(self, ext_id: str, pids: List[str]) -> None:
        """A plugin uninstalled, or taken off these printers: its data on
        each goes (the Web UI link typed in its Settings)."""
        for pid in pids:
            p = self.printers.get(pid)
            if p is None:
                continue
            links = (p.component.settings or {}).get("plugin_links") or {}
            if ext_id in links:
                try:
                    await p.component.set_plugin_link(ext_id, "")
                except Exception:
                    logging.exception("[pushraker] %s: %s's link not "
                                      "cleared", pid, ext_id)

    @staticmethod
    def _hardware(p: Printer) -> List[str]:
        """What a printer has, as plugins are matched to it: its objects,
        and an RTSP camera that needs the FFmpeg plugin (Moonraker's
        webcams: no object says it)."""
        c = p.component
        objs = list(c.printer.objects)
        if "rtsp_camera" not in objs and cfgmod.wants_rtsp(
                c.settings or {}, getattr(c, "env", None)):
            objs.append("rtsp_camera")
        return objs

    def plugins(self, screens: Optional[Dict[str, Dict[str, Any]]] = None
                ) -> List[Dict[str, Any]]:
        """The Pushraker tab's Plugins: the official plugins and every
        third-party addition (harnesses come and go with their printers,
        so the official ones aren't listed). "in_use": the printers that
        need it."""
        reg = extensions.REGISTRY
        out = []
        ups = {u["id"]: u for u in reg.updates()}
        for x in obicomod.LINK.describe(reg.overview([], on_printer=False)):
            if x["kind"] == "harness" and not x["third_party"]:
                continue
            man = reg.manifest(x["id"]) or {}
            off = self.conf.get("plugins_off") or {}
            # Each printer: whether it fits (its hardware is seen) and
            # whether the plugin is on for it (Settings)
            each = []
            for p in self.printers.values():
                if x["id"] == "helixscreen":
                    # HelixScreen: on the printers that have it, added
                    # to each one's screen
                    sc = (screens or {}).get(p.id) or {}
                    each.append({"id": p.id, "name": p.display_name(),
                                 "fits": bool(sc.get("helixscreen")),
                                 "on": bool(sc.get("added")),
                                 # Pushraker's settings there, not this
                                 # install's (its own, another's, by hand)
                                 "taken": bool(sc.get("other")
                                               or sc.get("by_hand")),
                                 # What's on its screen ("": unknown),
                                 # and whether that's older than the
                                 # plugin here
                                 "version": str(sc.get("version") or ""),
                                 "behind": bool(sc.get("added"))
                                 and not sc.get("current")})
                    continue
                fits = extensions.matches(man, self._hardware(p), False) \
                    or p.harness() == x["id"]
                each.append({"id": p.id, "name": p.display_name(),
                             "fits": fits,
                             "on": x["id"] not in (off.get(p.id) or ()),
                             # Its web page on this printer (Settings ›
                             # Web UI): {"default", "typed"}, or none
                             "link": p.component.plugin_links().get(
                                 x["id"]) or None})
            each.sort(key=lambda e: e["name"].lower())
            users = [e["name"] for e in each if e["fits"]
                     and (e["on"] or man.get("global"))]
            # One for every printer (FFmpeg): no printers to choose (the
            # ones that need it are still said, and it's suggested)
            if man.get("global"):
                each = []
            out.append({"id": x["id"], "name": x["name"],
                        "description": x["description"],
                        "url": man.get("url") or x.get("source") or "",
                        "third_party": x["third_party"],
                        "kind": x["kind"], "installed": x["installed"],
                        "matchable": x["matchable"],
                        "note": x.get("note") or "",
                        "docs": x.get("docs") or "",
                        # " (62 KB)": for "Downloading the … plugin"
                        "size": download_size(x["id"]),
                        # "2.0 MB": next to the version offered
                        "size_text": extensions.size_text(x["id"]),
                        "global": bool(man.get("global")),
                        "options": x.get("options") or [],
                        # (Obico: how the connection to its server stands)
                        "status": x.get("status"),
                        "enabled": x.get("enabled"),
                        "changed_notes": self._changed_notes(x["id"]),
                        "build": extensions.build_name(
                            extensions.build_key())
                        if man.get("builds") is not None else "",
                        "type": x.get("type") or "",
                        "version": x.get("version") or "",
                        # A newer version (Check for updates): {latest,
                        # requires, ok}
                        "update": ups.get(x["id"]),
                        "auto": reg.auto(x["id"]),
                        "custom": x.get("custom", False),
                        "experimental": x.get("experimental", False),
                        "replaces": x.get("replaces", ""),
                        "held": x.get("held", False),
                        "printers": each if x["kind"] == "plugin" else [],
                        "in_use": users, "error": x["error"]})
        return sorted(out, key=lambda x: (x["third_party"],
                                          x["name"].lower()))

    async def h_plugins(self, request: web.Request) -> web.Response:
        """GET: the list. POST {"action": "install"|"remove", "id"},
        {"action": "repo", "url"} or {"action": "upload", "name", "data":
        a .zip, base64} (third party, at the user's risk)."""
        error, done = "", ""
        replaces: Optional[Dict[str, str]] = None
        # What it did, for the console (an install: each download)
        connected: Optional[Dict[str, Any]] = None
        lines: List[str] = []
        if request.method == "POST":
            body = await request.json()
            action = str(body.get("action") or "")
            reg = extensions.REGISTRY
            loop = asyncio.get_event_loop()
            if action == "banner":
                cur = body.get("current")
                # (off the loop: the registry's lock is held through a
                # plugin's whole download)
                return web.json_response({
                    "closed": await loop.run_in_executor(
                        lowprio.POOL, reg.banner,
                        cur if isinstance(cur, list) else [],
                        bool(body.get("close")))})
            try:
                ext_id = str(body.get("id") or "")
                if action in ("install", "remove", "printers", "repo",
                              "upload"):
                    # Never under a print (a plugin's code changes; every
                    # printer's plugins are worked out again)
                    self._not_printing("" if action in ("repo", "upload")
                                       else ext_id)
                if action == "install":
                    had = reg.installed(ext_id)
                    await loop.run_in_executor(lowprio.POOL, reg.install,
                                               ext_id, lines)
                    done = i18n.t("srv.host.px.installed", name=ext_id)
                    offered = body.get("for") \
                        if isinstance(body.get("for"), list) else ()
                    is_plugin = (reg.manifest(ext_id) or {}).get(
                        "kind") == "plugin"
                    if is_plugin and had and offered:
                        # Already here, offered for one more printer: on
                        # for it too, the others as they are
                        on = {str(x) for x in offered}
                        for pid, p in self.printers.items():
                            if pid in on or str(p.display_name()) in on:
                                self._plugin_on(ext_id, pid)
                    elif is_plugin:
                        # On no printer until the user installs it on one
                        # (its Settings), but the ones it was offered for
                        self._plugin_off_everywhere(ext_id, offered)
                elif action == "remove":
                    if ext_id not in reg.catalog and \
                            ext_id not in reg.third_party():
                        raise RuntimeError(i18n.t(
                            "srv.host.px.missing", name=ext_id))
                    shown = str((reg.manifest(ext_id) or {}).get("name")
                                or ext_id)
                    if ext_id == "helixscreen":
                        # Its part on each printer's screen goes with it
                        await self._screens_follow("remove", lines)
                    await loop.run_in_executor(lowprio.POOL, reg.remove,
                                               ext_id)
                    # Its data goes with it: each printer's typed Web UI
                    # link and its on/off choices
                    await self._forget_plugin(ext_id, list(self.printers))
                    # (what was changed in its own notifications stays,
                    # unless the user said to delete that too)
                    for p in list(self.printers.values()) \
                            if body.get("delete_notes") is True else ():
                        try:
                            await p.component.forget_plugin_rows(ext_id)
                        except Exception:
                            logging.exception("[pushraker] %s: %s's "
                                              "notifications not cleared",
                                              p.id, ext_id)
                    off = dict(self.conf.get("plugins_off") or {})
                    for pid in list(off):
                        ids = [i for i in off[pid] or [] if i != ext_id]
                        if ids:
                            off[pid] = ids
                        else:
                            off.pop(pid)
                    self.conf["plugins_off"] = off
                    self.save()
                    done = i18n.t("srv.host.px.removed", name=shown)
                elif action == "check":
                    ups = await loop.run_in_executor(
                        lowprio.POOL, reg.check_updates)
                    done = i18n.t("srv.host.px.no_updates") \
                        if not ups else ", ".join(
                        f"{u['name']} {u['latest']}" for u in ups)
                elif action == "update":
                    self._not_printing(ext_id)
                    await loop.run_in_executor(lowprio.POOL, reg.update,
                                               ext_id, lines)
                    if ext_id == "helixscreen":
                        await self._screens_follow("update", lines)
                elif action == "link":
                    # Settings › Web UI: one printer's link to the plugin's
                    # page, typed or back to the default
                    p = self.printers.get(str(body.get("printer") or ""))
                    if p is None:
                        raise RuntimeError(i18n.t("srv.host.no_printer"))
                    try:
                        await p.component.set_plugin_link(
                            ext_id, str(body.get("url") or ""))
                    except cfgmod.ConfigError as e:
                        raise RuntimeError(str(e))
                    done = i18n.t("srv.host.px.link.set",
                                  name=p.display_name()) \
                        if body.get("url") else i18n.t(
                            "srv.host.px.link.default", name=p.display_name())
                elif action == "option":
                    # Settings › one of the plugin's own settings
                    await loop.run_in_executor(
                        lowprio.POOL, reg.set_option, ext_id,
                        str(body.get("key") or ""), body.get("value"))
                    done = i18n.t("srv.host.px.option", name=str(
                        (reg.manifest(ext_id) or {}).get("name") or ext_id))
                    if ext_id == obicomod.ID:
                        await obicomod.LINK.changed()
                elif action == "connect" and ext_id == obicomod.ID:
                    # Settings › Connect: at once, not at Save & Apply
                    connected = await obicomod.connect(body)
                elif action == "enable":
                    self._not_printing(ext_id)
                    on = bool(body.get("on"))
                    await loop.run_in_executor(lowprio.POOL, reg.set_enabled,
                                               ext_id, on)
                    done = i18n.t("srv.cmp.ext.enabled" if on
                                  else "srv.cmp.ext.disabled", plugin=str(
                        (reg.manifest(ext_id) or {}).get("name") or ext_id))
                elif action == "auto":
                    await loop.run_in_executor(
                        lowprio.POOL, reg.set_auto, ext_id,
                        bool(body.get("on")))
                    shown = str((reg.manifest(ext_id) or {}).get("name")
                                or ext_id)
                    done = i18n.t("srv.host.px.auto.on", name=shown) \
                        if body.get("on") else \
                        i18n.t("srv.host.px.auto.off", name=shown)
                elif action == "printers" and ext_id == "helixscreen":
                    # Settings HelixScreen: installed on (or updated on) the
                    # screens asked for, removed from the others asked
                    # for. One printer failing is said; the rest go on
                    sc = await self.screens()
                    todo = [(str(i), "add") for i in body.get("install")
                            or []] + [(str(i), "remove")
                                      for i in body.get("uninstall") or []]
                    for pid, go in todo:
                        p = self.printers.get(pid)
                        if p is None:
                            continue
                        if not (getattr(p.client, "connected", None)
                                and p.client.connected.is_set()):
                            # (what is on its screen isn't known)
                            lines.append("!! " + i18n.t(
                                "srv.host.px.screen.offline",
                                name=p.display_name()))
                            continue
                        st = sc.get(pid) or {}
                        if go == "remove" and not st.get("added"):
                            continue
                        if go == "add" and not st.get("helixscreen"):
                            lines.append("!! " + i18n.t(
                                "srv.host.px.screen.none",
                                name=p.display_name()))
                            continue
                        try:
                            await p.component._ep_screen(
                                Request("POST", {"action": go}))
                            lines.append(
                                i18n.t("srv.host.px.screen.installed",
                                       name=p.display_name())
                                if go == "add" else
                                i18n.t("srv.host.px.screen.uninstalled",
                                       name=p.display_name()))
                        except Exception as e:
                            lines.append("!! " + i18n.t(
                                "srv.host.px.screen.failed",
                                name=p.display_name(),
                                error=getattr(e, "message", None) or e))
                    done = i18n.t("srv.host.px.screen.same") \
                        if not lines else ""
                elif action == "printers":
                    # Settings: the printers it's off for
                    # ("install" / "uninstall": the printers asked for;
                    # the others stay as they are). Only on a printer
                    # whose hardware is seen
                    man = reg.manifest(ext_id) or {}
                    fits = {pid for pid, p in self.printers.items()
                            if extensions.matches(
                                man, list(p.component.printer.objects),
                                False)}
                    no = [str(self.printers[i].display_name())
                          for i in body.get("install") or []
                          if i in self.printers and i not in fits]
                    if no:
                        raise RuntimeError(i18n.t(
                            "srv.host.px.no_hardware", printers=", ".join(no)))
                    off = dict(self.conf.get("plugins_off") or {})
                    was = {pid for pid in self.printers
                           if ext_id in (off.get(pid) or ())}
                    want = (was | set(str(i) for i in body.get("uninstall")
                                      or [])) \
                        - set(str(i) for i in body.get("install") or [])
                    for pid in self.printers:
                        ids = [i for i in off.get(pid) or [] if i != ext_id]
                        if pid in want:
                            ids.append(ext_id)
                        if ids:
                            off[pid] = ids
                        else:
                            off.pop(pid, None)
                    self.conf["plugins_off"] = off
                    self.save()
                    name = str(man.get("name") or ext_id)
                    for i in body.get("install") or []:
                        if i in self.printers and i in was:
                            lines.append(i18n.t(
                                "srv.host.px.added", plugin=name,
                                printer=self.printers[i].display_name()))
                    for i in body.get("uninstall") or []:
                        if i in self.printers and i not in was:
                            lines.append(i18n.t(
                                "srv.host.px.taken_off", plugin=name,
                                printer=self.printers[i].display_name()))
                    # Off a printer: its data there goes (the typed link)
                    await self._forget_plugin(
                        ext_id, [str(i) for i in body.get("uninstall") or []
                                 if i in self.printers])
                    done = "" if lines else i18n.t(
                        "srv.host.px.same", name=name)
                elif action == "repo":
                    here = set(reg.third_party())
                    got = await loop.run_in_executor(
                        lowprio.POOL, reg.install_repo,
                        str(body.get("url") or ""), None,
                        bool(body.get("replace")))
                    done = i18n.t("srv.host.px.third", names=", ".join(got))
                    self._third_off(got, here)
                elif action == "upload":
                    from ..component import _b64_file
                    here = set(reg.third_party())
                    blob = await loop.run_in_executor(
                        lowprio.POOL, _b64_file, str(body.get("data") or ""))
                    got = await loop.run_in_executor(
                        lowprio.POOL, reg.install_upload, blob,
                        str(body.get("name") or ""),
                        bool(body.get("replace")))
                    done = i18n.t("srv.host.px.third", names=", ".join(got))
                    self._third_off(got, here)
                elif action == "versions":
                    # Settings › Install another version: the list only
                    vs = await loop.run_in_executor(
                        lowprio.POOL, reg.versions, ext_id)
                    return web.json_response({"versions": vs, "error": ""})
                elif action == "revert":
                    # Someone else's version gone, Pushraker's own back
                    if not reg.custom(ext_id):
                        raise RuntimeError(i18n.t("srv.host.px.own",
                                                  name=ext_id))
                    self._not_printing(ext_id)
                    name = str(reg.catalog[ext_id].get("name") or ext_id)
                    await loop.run_in_executor(lowprio.POOL, reg.remove,
                                               ext_id)
                    lines.append(i18n.t("srv.host.px.reverted", name=name))
                    if ext_id == "helixscreen" and reg.installed(ext_id):
                        await self._screens_follow("update", lines)
                elif action in ("version", "release"):
                    self._not_printing(ext_id)
                    if action == "version":
                        v = str(body.get("version") or "")
                        await loop.run_in_executor(
                            lowprio.POOL, reg.install_version, ext_id, v,
                            lines)
                    else:
                        await loop.run_in_executor(
                            lowprio.POOL, reg.release, ext_id, lines)
                    if ext_id == "helixscreen":
                        await self._screens_follow("update", lines)
                else:
                    raise RuntimeError("Unknown action")
            except extensions.Replaces as e:
                error = str(e)
                replaces = {"id": e.ext_id, "name": e.name,
                            "current": e.current,
                            # Ours isn't on this machine: nothing is
                            # replaced, this one is used in its stead
                            "installed": reg.installed(e.ext_id)}
            except Exception as e:
                if request.method == "POST" and \
                        str(body.get("action")) == "versions":
                    return web.json_response({"versions": [],
                                              "error": str(e)})
                error = str(e) or type(e).__name__
            if not error and action not in ("check", "auto", "link", "option",
                                            "connect"):
                # At once, on every printer that's connected
                for p in list(self.printers.values()):
                    try:
                        await p.component._repick()
                    except Exception as e:
                        log.warning("[pushraker] %s: plugins: %s",
                                    p.conf.get("name"), e)
            if action in obicomod.CHANGES:
                await obicomod.LINK.refresh()
        return web.json_response({"plugins": self.plugins(
            await self.screens()), "done": done,
                                  "harness_list": self.harness_list(),
                                  "harness_other": extensions.REGISTRY.harnesses_other(),
                                  # A third-party one with an official
                                  # one's id: the page asks first
                                  "replaces": replaces,
                                  # Plugin updates: when last checked, and
                                  # whether Pushraker checks by itself
                                  "checked": extensions.REGISTRY.checked(),
                                  "auto_global": bool(selfupdate.auto),
                                  # Older macros left to the user
                                  "macros": [
                                      dict(p.component.macros_old, id=i,
                                           name=p.display_name())
                                      for i, p in self.printers.items()
                                      if getattr(p.component, "macros_old",
                                                 None)],
                                  "lines": lines or ([done] if done else []),
                                  "connected": connected,
                                  "error": error})

    async def h_restart(self, request: web.Request) -> web.Response:
        """Klipper restarted when the user presses it (the macros take
        effect then); refused while the printer prints or does anything
        else (homing, a mesh, heating), and when it doesn't say. RESTART (the config
        reloaded), not FIRMWARE_RESTART, which resets the boards too,
        except where the printer can't home after RESTART
        (Printer.restart_call: the Creality Hi)."""
        p = self._printer(request)
        try:
            st = await p.client.call("printer.objects.query", {
                "objects": {"print_stats": ["state"],
                            "idle_timeout": ["state"]}})
            status = (st or {}).get("status") or {}
            state = (status.get("print_stats") or {}).get("state")
            no = ""
            if state in ("printing", "paused"):
                no = i18n.t("srv.host.restart.printing")
            elif not state:
                # A Klipper that didn't start (a wrong setting) has no
                # print, and is what a restart is for
                info = await p.client.call("printer.info")
                if (info or {}).get("state") not in ("error", "shutdown"):
                    no = i18n.t("srv.host.restart.unknown")
            elif not await macros.idle(p.client):
                no = i18n.t("srv.host.restart.busy")
            if no:
                return web.json_response({"error": {"message": no}},
                                         status=409)
            await macros.restart(p.client, p.component.printer)
        except Exception as e:
            return web.json_response({"error": {"message": str(e)}},
                                     status=502)
        return web.json_response({"restarted": True})

    def page_url(self, printer_id: str) -> str:
        """A printer's page here as the printers' web UIs reach it (the
        Mainsail sidebar link): "" until the pushraker address is set."""
        addr = str(self.conf.get("address") or "")
        if not addr:
            return ""
        port = int(self.conf.get("public_port") or self.conf.get("port")
                   or PORT)
        return f"http://{netloc(addr)}:{port}/p/{printer_id}/"

    async def _relink(self) -> None:
        """The address or port changed: each printer's camera bridge is
        there (its notifications' Live Camera), its sidebar link written
        again."""
        for p in list(self.printers.values()):
            c = p.component
            try:
                await c._reload("Pushraker's address")
            except Exception as e:
                log.info("[pushraker] %s: address: %s", p.id, e)
            if c._sidebar_want:
                c._sidebar_want = None
                try:
                    await c._mainsail_link()
                except Exception as e:
                    log.info("[pushraker] %s: sidebar link: %s", p.id, e)

    async def h_own_address(self, request: web.Request) -> web.Response:
        body = await request.json()
        addr = str(body.get("address") or "").strip()
        err = address_error(addr)
        if err:
            return web.json_response({"error": {"message": err}},
                                     status=400)
        self.conf["address"] = addr
        self.save()
        asyncio.ensure_future(self._relink())
        return web.json_response({"address": addr})

    # -- away from home with Tailscale (standalone.tailscale) --

    def ts_site(self) -> int:
        """This install's 4via6 site number: chosen at random on the first
        start (100 to 65535: two installs on one tailnet rarely share one;
        every Docker install has the same data folder, so it can't come
        from that), then kept in standalone.json."""
        try:
            n = int(self.conf.get("tailscale_site"))
            if 1 <= n <= tailscale.SITE_MAX:
                return n
        except (TypeError, ValueError):
            pass
        n = tailscale.SITE_FIRST + secrets.randbelow(
            tailscale.SITE_MAX - tailscale.SITE_FIRST + 1)
        self.conf["tailscale_site"] = n
        try:
            self.save()
        except OSError:
            pass            # (at a start: run() says it; the next save has it)
        return n

    def ts_chosen(self, pid: str) -> bool:
        """Whether a printer is among those reached through Tailscale
        (all of them until the user unticks one)."""
        ids = self.conf.get("tailscale_ids")
        return ids is None or pid in ids

    async def _ts_printers(self, site: int) -> List[Dict[str, Any]]:
        """Each printer: its IPv4 address (a name looked up), its 4via6
        route and MagicDNS name, whether it's ticked, and the port Test
        tries first (the UI link's, when the UI link is on the printer's
        own address)."""
        out = []
        loop = asyncio.get_event_loop()
        for p in sorted(self.printers.values(),
                        key=lambda x: str(x.display_name()).lower()):
            host = urllib.parse.urlsplit(p.conf["url"]).hostname or ""
            ip, err = "", ""
            try:
                ip = str(ipaddress.IPv4Address(host))
            except ValueError:
                try:
                    infos = await loop.getaddrinfo(host, None,
                                                   family=socket.AF_INET)
                    ip = infos[0][4][0] if infos else ""
                except OSError:
                    pass
                if not ip:
                    err = i18n.t("srv.host.ts.no_ip", host=host)
            if ip:
                a = ipaddress.IPv4Address(ip)
                if a.is_loopback or a.is_unspecified or a.is_link_local \
                        or a.is_multicast:
                    # This computer itself (or no real address): never
                    # routed to from the tailnet
                    err = i18n.t("srv.host.ts.itself", address=ip)
                    ip = ""
            item = {"id": p.id, "name": p.display_name(), "ip": ip,
                    "error": err, "route": "", "via": "", "port": None,
                    "on": self.ts_chosen(p.id)}
            if ip:
                item["route"] = tailscale.via6(site, ip)
                item["via"] = tailscale.via_name(site, ip)
                port = None
                try:
                    cfg = await p.component._ep_config(Request("GET", {}))
                    u = urllib.parse.urlsplit(
                        str((cfg or {}).get("printer_url") or ""))
                    if u.hostname in (host, ip, item["via"]):
                        port = u.port
                except Exception:
                    pass
                item["port"] = port
            out.append(item)
        return out

    @staticmethod
    def _ts_part(failed: List[Tuple[str, Exception]]) -> web.Response:
        """The site number is changed, but not for these printers."""
        return web.json_response({"error": {"message": i18n.t(
            "srv.host.ts.part", printers=", ".join(n for n, _e in failed),
            error=failed[0][1])}}, status=502)

    async def h_tailscale(self, request: web.Request) -> web.Response:
        """GET: Tailscale on this computer (when its socket is reachable),
        the site number, and each printer's route and name, with the
        command to run when Pushraker can't advertise them itself.
        POST action=site (site): another site number. action=advertise:
        the printers' routes added to this computer's advertised routes
        (Pushraker's earlier ones replaced, the rest kept). action=choose
        (ids): the printers ticked. action=links (ids): those printers' UI
        links on their Tailscale names (the other links on their buttons
        follow). action=test (id): whether that printer answers on its
        4via6 address from here."""
        body: Dict[str, Any] = {}
        if request.method == "POST":
            try:
                body = await request.json()
            except Exception:
                body = {}
        action = str(body.get("action") or "")
        api = tailscale.LocalAPI()
        if action == "site":
            try:
                n = int(body.get("site"))
            except (TypeError, ValueError):
                n = 0
            if not 1 <= n <= tailscale.SITE_MAX:
                return web.json_response({"error": {"message": i18n.t(
                    "srv.host.ts.site", max=tailscale.SITE_MAX)}}, status=400)
            # The earlier site numbers: their routes are dropped too
            old = self.ts_site()
            sites = [int(x) for x in self.conf.get("tailscale_old_sites")
                     or [] if str(x).isdigit() and int(x) != n]
            if old != n:
                sites = list(dict.fromkeys(sites + [old]))[-20:]
                self.conf["tailscale_old_sites"] = sites
            self.conf["tailscale_site"] = n
            self.save()

            def moved(m: Any) -> str:
                return f"-via-{n}" if int(m.group(1)) in sites \
                    else str(m.group(0))
            # The printers whose remote access is on its Tailscale name:
            # on the new one (their links open nothing on the old). Also
            # one an earlier change couldn't be saved for
            failed: List[Tuple[str, Exception]] = []
            for pr in list(self.printers.values()):
                cur = str(self._settings_of(pr).get("remote_host") or "")
                new = re.sub(r"-via-(\d+)(?=\.|$)", moved, cur)
                if new != cur:
                    try:
                        await pr.component._ep_config(Request("POST", {
                            "remote_host": new}))
                    except Exception as e:
                        failed.append((pr.display_name(), e))
            if failed:
                return self._ts_part(failed)
        elif action == "choose":
            self.conf["tailscale_ids"] = [str(x) for x in body.get("ids")
                                          or [] if str(x) in self.printers]
            self.save()
        elif action == "reset":
            # Reset: another site number (the old one's routes dropped,
            # as when it's changed), every printer ticked, and a
            # printer's remote access on its Tailscale name back on its
            # own address
            old, failed = self.ts_site(), []
            for p in await self._ts_printers(old):
                pr = self.printers.get(p["id"])
                cur = str(self._settings_of(pr).get("remote_host")
                          or "") if pr is not None else ""
                if cur and (cur == p.get("via") or cur.endswith(".ts.net")
                            or "-via-" in cur):
                    try:
                        await pr.component._ep_config(Request("POST", {
                            "remote_host": p.get("ip") or scan.address_of(
                                pr.conf["url"]).split(":")[0]}))
                    except Exception as e:
                        failed.append((p["name"], e))
            self.conf["tailscale_old_sites"] = list(dict.fromkeys(
                [int(x) for x in self.conf.get("tailscale_old_sites") or []
                 if str(x).isdigit()] + [old]))[-20:]
            self.conf.pop("tailscale_site", None)
            self.conf.pop("tailscale_ids", None)
            self.save()
            self.ts_site()
            if failed:
                return self._ts_part(failed)
        site = self.ts_site()
        printers = await self._ts_printers(site)
        if action == "test":
            p = next((x for x in printers if x["id"] == str(body.get("id"))
                      and x["route"]), None)
            if not p:
                return web.json_response({"error": {"message": i18n.t(
                    "srv.host.no_printer")}},
                                         status=404)
            ok, detail = await tailscale.reach(p["route"], p["port"])
            return web.json_response({"id": p["id"], "ok": ok,
                                      "detail": detail})
        routes = [p["route"] for p in printers if p["route"] and p["on"]]
        old_sites = [int(x) for x in self.conf.get("tailscale_old_sites")
                     or [] if str(x).isdigit()]
        dropped = tuple(tailscale.site_prefix(n) for n in [site] + old_sites)
        mine = [str(r) for r in self.conf.get("tailscale_routes") or []]
        info: Dict[str, Any] = {"socket": api.present, "site": site,
                                "printers": printers}
        current: Optional[List[str]] = None
        if api.present:
            try:
                info.update(await api.status())
                current = await api.routes()
            except Exception as e:
                info["error"] = str(e) or type(e).__name__
        info["version_ok"] = tailscale.version_ok(info.get("version", ""))
        if action == "advertise":
            if current is None:
                return web.json_response({"error": {"message": info.get(
                    "error") or i18n.t("srv.host.ts.none")}}, status=409)
            if not info["version_ok"]:
                return web.json_response({"error": {"message": i18n.t(
                    "srv.host.ts.old",
                    version=info.get("version") or "?")}}, status=409)
            keep = [r for r in current if r not in mine
                    and not r.lower().startswith(dropped)]
            try:
                current = await api.set_routes(
                    list(dict.fromkeys(keep + routes)))
            except Exception as e:
                return web.json_response({"error": {"message": str(e)}},
                                         status=502)
            self.conf["tailscale_routes"] = routes
            self.save()
            mine = routes
        elif action == "links":
            # Each printer's remote access IP or hostname: its Tailscale
            # name (its buttons keep their own ports and paths). Not a
            # printer whose buttons open its maker's app (Bambu Lab)
            ids = {str(x) for x in body.get("ids") or []}
            done = []
            for p in printers:
                if p["id"] not in ids or not p["via"]:
                    continue
                pr = self.printers.get(p["id"])
                if cfgmod.has_app_ui(getattr(pr.component, "env", None)):
                    continue
                await pr.component._ep_config(Request("POST", {
                    "remote_host": p["via"]}))
                done.append(p["name"])
            info["linked"] = done
        info["advertised"] = [r for r in (current or []) if r in routes]
        info["command"] = tailscale.commands(routes, site, old_sites)
        info["command_rest"] = tailscale.command_rest(site, old_sites)
        return web.json_response(info)

    async def h_selfupdate(self, request: web.Request) -> web.Response:
        """Updating standalone pushraker (pushraker.selfupdate): how it was
        installed and the newest release (GET); with pip, the update and a
        restart (POST), not while any printer is printing."""
        if request.method == "GET":
            return web.json_response(selfupdate.status())
        try:
            body = await request.json()
        except Exception:
            body = {}
        action = str(body.get("action") or "")
        how = selfupdate.method()
        if action == "auto" and selfupdate.checks_itself(how):
            # Check for updates automatically, from Save & Apply
            selfupdate.set_auto(cfgmod.truthy(body.get("on")))
            return web.json_response(selfupdate.status())
        if action == "close":
            # The banner's ✕: that version skipped
            selfupdate.close_banner(body.get("version"))
            return web.json_response(selfupdate.status())
        if how not in selfupdate.CHECKABLE or \
                action not in ("check", "update"):
            return web.json_response({"error": {
                "message": "Invalid request"}}, status=400)
        try:
            new, err = (await selfupdate.check())["latest"], ""
        except Exception as e:
            new, err = "", i18n.t("srv.host.update.pypi", error=e)
        if action == "check":
            # Asked for: a version skipped with the banner's ✕ shows again
            selfupdate.close_banner("")
            out = selfupdate.status(new, err)
            # The plugins and harnesses too
            try:
                ups = await asyncio.get_event_loop().run_in_executor(
                    lowprio.POOL, extensions.REGISTRY.check_updates)
                out["plugins"] = [f"{u['name']} {u['latest']}"
                                  for u in ups or []]
            except Exception as e:
                log.info("[pushraker] plugin update check: %s", e)
                out["plugins"] = []
            return web.json_response(out)
        if how != "pip":
            return web.json_response({"error": {
                "message": i18n.t("srv.host.update.how")}}, status=400)
        if not new or not selfupdate.newer(new):
            return web.json_response({"error": {
                "message": err or i18n.t("srv.host.update.none")}}, status=400)
        if self.printing():
            return web.json_response({"error": {
                "message": i18n.t("srv.host.update.printing")}}, status=409)
        # One update at a time (two tabs, a double click: two installs
        # ran side by side, and the first to end restarted Pushraker
        # under the other)
        if self.__dict__.get("_updating"):
            return web.json_response({"error": {
                "message": i18n.t("srv.host.update.running")}}, status=409)
        self._updating = True
        try:
            await selfupdate.pip_install(new, standalone=True)
        except Exception as e:
            self._updating = False
            return web.json_response({"error": {"message": str(e)}},
                                     status=502)
        # (left set: Pushraker restarts in a second; with a print begun
        # while pip ran, up to 15 minutes, once no printer prints)
        async def restart() -> None:
            await asyncio.sleep(1.)
            if self.printing():
                log.info("[pushraker] updated: Pushraker restarts when "
                         "no printer is printing")
            while self.printing():
                await asyncio.sleep(RESTART_POLL)
            selfupdate.restart_self()
        self._restarting = asyncio.ensure_future(restart())
        return web.json_response({"version": new, "restarting": True})

    async def h_language(self, request: web.Request) -> web.Response:
        """Pushraker › General's language list: this Pushraker's language
        from now on, for every printer (the page opens again in it)."""
        try:
            body = await request.json()
        except Exception:
            body = {}
        code = i18n.set_language(await i18n.ready(
            (body or {}).get("language")))
        self.conf["language"] = code
        self.save()
        return web.json_response({"language": code})

    async def h_password(self, request: web.Request) -> web.Response:
        body = await request.json()
        pw = str(body.get("password") or "")
        self.conf["password"] = (await asyncio.get_event_loop()
                                 .run_in_executor(None, hash_password, pw)) \
            if pw else None
        self.conf["secret"] = secrets.token_hex(32)
        self.save()
        resp = web.json_response({"password": bool(pw)})
        if pw:
            exp = int(time.time()) + SESSION_DAYS * 86400
            resp.set_cookie(COOKIE, self._token(exp), max_age=SESSION_DAYS
                            * 86400, httponly=True, samesite="Lax")
        return resp

    async def h_page_redirect(self, request: web.Request) -> web.Response:
        raise web.HTTPFound(request.path + "/")

    async def h_page(self, request: web.Request) -> web.Response:
        p = self._printer(request)
        asked = Request("GET", dict(request.query))
        asked.page_bytes = True     # type: ignore[attr-defined]
        page = await p.component._ep_page(asked)
        # (a megabyte otherwise, to a phone far away too)
        packed = "gzip" in request.headers.get("Accept-Encoding", "").lower()
        def js(v: Any) -> str:
            # (no < at all: a printer named "<!--<script>" kept the script
            # from ending)
            return json.dumps(v).replace("<", "\\u003c")
        boot = "<script>window.PUSHRAKER_BASE=%s;window.PUSHRAKER_PRINTER=%s;"\
               "window.PUSHRAKER_PRINTERS=%s;window.PUSHRAKER_HARNESSES=%s;"\
               "</script>" % (
                   js(f"/p/{p.id}"), js(p.id),
                   js([{"id": x.id, "name": x.display_name(),
                        "address": scan.address_of(x.conf["url"]),
                        # The harness chosen when added ("": detected)
                        "harness": x.conf.get("harness") or "",
                        "connector": x.conf.get("connector") or CONNECTOR,
                        # A Bambu Lab or Elegoo printer's serial number (a
                        # backup holds it; never its access code)
                        "serial": str(x.conf.get("username") or "")
                        if x.conf.get("connector") in OTHER_CONNECTORS
                        else "",
                        # How it is reached (Elegoo, Marlin)
                        "way": x.way(),
                        # Which box its General tab has for its access
                        # code, key or password (never what is stored)
                        "login": x.login(),
                        "login_user": str(x.conf.get("username") or "")
                        if x.login() == "user" else "",
                        "login_saved": bool(x.conf.get("api_key")
                                            or x.conf.get("password")),
                        # Not connected: the harness it will run with,
                        # and why it isn't connected (the General tab)
                        "connected": x.client.connected.is_set(),
                        "enabled": bool((x.component.settings or {}).get(
                            "enabled")),
                        "error": x.client.last_error or "",
                        "other": x.other(),
                        "offline_since": getattr(x.shim, "_lost_at", None),
                        "harness_name": x.harness_name(),
                        "connector_name": x.connector_name()}
                       for x in self.printers.values()]),
                   js(self.harnesses()))
        boot += "<script>window.PUSHRAKER_EMBED=true;" \
            "window.PUSHRAKER_COUNTDOWN=%s;</script>" % js(self.countdown())
        # (what the page sends with a request that changes something)
        boot += "<script>window.PUSHRAKER_KEY=%s;</script>" % js(door.KEY)

        def whole(page: bytes) -> bytes:
            panels, modals = _home_parts(dict(request.query))
            top = (boot + _HOME_STYLE).encode("utf-8")
            page = page.replace(b"</head>", top + b"</head>", 1) \
                if b"</head>" in page else boot.encode("utf-8") + page
            # The Pushraker panels with the printer's tabs, their script
            # after the page's (it uses window.PushrakerPage)
            page = page.replace(
                b'<div class="tb-main nt-body">',
                b'<div class="tb-main nt-body">' + panels.encode("utf-8"), 1)
            i = page.rindex(b"</body>")
            parts = (page[:i], (modals + _HOME_SCRIPT).encode("utf-8"),
                     page[i:])
            if not packed:
                return b"".join(parts)
            z = zlib.compressobj(5, zlib.DEFLATED, 31)
            return b"".join([z.compress(x) for x in parts] + [z.flush()])
        # (hundreds of kilobytes put together: off the event loop)
        headers = {"Vary": "Accept-Encoding"}
        if packed:
            headers["Content-Encoding"] = "gzip"
        return web.Response(body=await lowprio.run(whole, page),
                            content_type="text/html", charset="utf-8",
                            headers=headers)

    async def h_system_info(self, request: web.Request) -> web.Response:
        """The printer's own system info (its network interfaces, for the
        page's UI link Fill in: wlan0, eth0, tailscale0)."""
        p = self._printer(request)
        try:
            res = await p.client.http_json("GET", "/machine/system_info")
        except Exception as e:
            return web.json_response({"error": {"message": str(e)}},
                                     status=502)
        return web.json_response({"result": res})

    @staticmethod
    def _bridge(p: Printer) -> Any:
        """What a printer's camera bridge reads from (its connector's
        own live view, or its RTSP camera's). 404 when the printer has
        none, or no Live Camera button uses it."""
        cam = p.component.bridge()
        if cam is None:
            raise web.HTTPNotFound(text=i18n.t("srv.host.live.none"))
        lc = (getattr(p.component, "settings", None) or {}).get(
            "live_camera") or ""
        # Only while the Live Camera link is it: chosen (a Bambu Lab
        # printer: while a button is the Live Camera), or, for a camera
        # that only sends RTSP, while no other address is set
        if lc != "bridge" and (lc or cam is p.client):
            raise web.HTTPNotFound(text=i18n.t("srv.host.live.off"))
        return cam

    async def h_live_page(self, request: web.Request) -> web.Response:
        """The Live Camera link's bridge: the printer's camera, live, on a
        page of its own (a Bambu Lab printer's, which has no web UI)."""
        p = self._printer(request)
        try:
            self._bridge(p)
        except web.HTTPNotFound as e:
            return web.Response(content_type="text/html", status=404,
                                text=livepage.nothing(p.display_name(),
                                                      str(e.text or "")))
        return web.Response(content_type="text/html",
                            text=livepage.page(p.display_name()))

    async def h_live_video(self, request: web.Request) -> web.StreamResponse:
        """The camera's own video, where it has one to pass on (an RTSP
        camera: fragmented MP4, its type in Content-Type for the page to
        ask the browser about). 404 where there's none: the page shows
        the pictures (live.mjpeg) instead."""
        p = self._printer(request)
        cam = self._bridge(p)
        if not hasattr(cam, "live_video"):
            raise web.HTTPNotFound(text=i18n.t("srv.host.live.no_video"))
        gen = cam.live_video()
        try:
            try:
                with self._streaming():
                    mime, header = await gen.__anext__()
            except StopAsyncIteration:
                raise web.HTTPNotFound(text=str(getattr(
                    cam, "video_error", "")
                    or i18n.t("srv.host.live.video")))
            resp = web.StreamResponse(headers={
                "Content-Type": mime, "Cache-Control": "no-store"})
            await resp.prepare(request)
            try:
                with self._streaming():
                    await resp.write(header)
                    async for part in gen:
                        await resp.write(part)
            except (ConnectionResetError, asyncio.CancelledError):
                pass
            return resp
        finally:
            await gen.aclose()

    async def h_live_why(self, request: web.Request) -> web.Response:
        """Why the camera bridge last showed nothing (for its page)."""
        p = self._printer(request)
        cam = p.component.bridge()
        if cam is None:
            raise web.HTTPNotFound(text=i18n.t("srv.host.live.none"))
        if request.query.get("video") is not None:
            # (for looking into a bad picture: why the video last
            # stopped, and what FFmpeg warned of while passing it on)
            return web.json_response({
                "error": str(getattr(cam, "video_error", "") or ""),
                "notes": list(getattr(cam, "video_notes", None) or [])},
                headers={"Cache-Control": "no-store"})
        why = str(getattr(cam, "live_error", "") or "")
        return web.Response(text=i18n.t(
            "srv.host.live.why", error=why) if why else "", headers={
                                "Cache-Control": "no-store"})

    async def h_live(self, request: web.Request) -> web.StreamResponse:
        """The camera as MJPEG: each picture as the printer sends it."""
        p = self._printer(request)
        cam = self._bridge(p)
        resp = web.StreamResponse(headers={
            "Content-Type": "multipart/x-mixed-replace; boundary=frame",
            "Cache-Control": "no-store"})
        await resp.prepare(request)
        try:
            with self._streaming():
                async for jpg in cam.live():
                    await resp.write(
                        b"--frame\r\nContent-Type: image/jpeg\r\n"
                        b"Content-Length: " + str(len(jpg)).encode()
                        + b"\r\n\r\n" + jpg + b"\r\n")
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        return resp

    @staticmethod
    async def _hook_body(request: web.Request) -> bytes:
        """What an incoming webhook sent. More than HOOK_BODY: _HookLarge,
        unread when it says its size, else once that much has come (as it is
        unpacked). Without its key in the address, HOOK_KEYLESS_BODY."""
        most = HOOK_BODY if request.query.get("key") else HOOK_KEYLESS_BODY
        if (request.content_length or 0) > most:
            raise _HookLarge
        body = bytearray()
        async for part in request.content.iter_chunked(64 * 1024):
            body += part
            if len(body) > most:
                raise _HookLarge
        return bytes(body)

    @staticmethod
    def hook_may_send(p: Printer, request: web.Request) -> bool:
        """Whether an incoming webhook's body is read: its key (in the
        address, where Copy puts it) is one of this printer's. A key
        sent in the body instead is looked for only in a small body."""
        key = request.query.get("key")
        if not key:
            size = request.content_length
            return size is not None and size <= HOOK_KEYLESS_BODY
        return p.component._hook_for(str(key)) is not None

    async def _last_dest_gone(self, res: Any) -> None:
        """A save removed the last destination: the printers it left with
        notifications on and nowhere to send them, in its answer."""
        off = await self._off_without_dests()
        if off and isinstance(res, dict):
            res["notes"] = list(res.get("notes") or []) + [i18n.t(
                "srv.host.dests.none_left", printers=", ".join(off))]

    def _name_checked(self, p: Printer, path: str,
                      args: Dict[str, Any]) -> str:
        """A save or a restore that would give a printer another one's
        name. A save: why it's refused ("" when it isn't); a restore keeps
        the name the printer has. Printers that share a name since before
        this can be saved as they are."""
        def taken(name: Any) -> bool:
            name = str(name or "").strip()
            return name.casefold() != p.display_name().casefold() and \
                self.name_taken(name, p.id)
        page = args.get("page")
        was = page.get("was") if isinstance(page, dict) else None
        if path.endswith("/config") and taken(args.get("name")) and not (
                # (sent as it was when the page was opened: not renamed)
                isinstance(was, dict) and was.get("name") == args["name"]):
            why = i18n.t("srv.host.name_taken",
                         name=str(args["name"]).strip())
            # (what the page asks for next, to outline the field)
            p.component._save_problem = {"message": why, "field": "name",
                                         "dest": ""}
            return why
        printer = args.get("printer")
        if path.endswith("/backup") and args.get("how") == "apply" and \
                isinstance(printer, dict) and \
                isinstance(printer.get("settings"), dict) and \
                taken(printer["settings"].get("name")):
            args["printer"] = dict(printer, settings={
                k: v for k, v in printer["settings"].items() if k != "name"})
        return ""

    async def h_api(self, request: web.Request) -> web.Response:
        p = self._printer(request)
        path = "/server/pushraker/" + request.match_info["name"]
        ep = p.shim.endpoints.get(path)
        if ep is None:
            return web.json_response({"error": {"message": "Not found"}},
                                     status=404)
        methods, handler, kw = ep
        if request.method not in methods:
            return web.json_response({"error": {
                "message": "Method not allowed"}}, status=405)
        args: Dict[str, Any] = dict(request.query)
        args.pop("lang", None)      # (_auth's)
        args.pop(door.ARG, None)
        if path.endswith("/hook"):
            # (Pushraker just started: its keys are read first)
            await p.component._settings_early()
        if path.endswith("/hook") and not self.hook_may_send(p, request):
            # The key is checked before the body is read: anyone can
            # reach an incoming webhook
            return web.json_response({"error": {"message": "unknown key"}},
                                     status=401)
        if request.can_read_body:
            try:
                body = json.loads(await self._hook_body(request)) \
                    if path.endswith("/hook") else await request.json()
            except _HookLarge:
                p.component._hook_large(str(request.query.get("key") or ""))
                return web.json_response({"error": {
                    "message": f"over {HOOK_BODY // (1024 * 1024)} MB"
                    if request.query.get("key") else
                    f"over {HOOK_KEYLESS_BODY // 1024} KB"}}, status=413)
            except Exception:
                body = None
            if isinstance(body, dict):
                args.update(body)
        if request.method == "POST" and (
                path.endswith("/codemirror")
                or path.endswith("/screen")
                and args.get("action") in ("add", "remove")
                or path.endswith("/extensions")
                and str(args.get("action") or "") not in PLUGIN_LOOKS):
            # As every plugin change: not while any printer prints (the
            # printer's own Pushraker only knows of itself)
            try:
                self._not_printing(str(args.get("id") or "helixscreen"))
            except RuntimeError as e:
                return web.json_response({"error": {"message": str(e)}},
                                         status=409)
        if request.method == "POST":
            refused = self._name_checked(p, path, args)
            if refused:
                return web.json_response({"error": {"message": refused}},
                                         status=400)
        shared = cfgmod.DestinationStore(self.data_dir)
        had: Set[str] = set()
        try:
            if path.endswith("/config") and "destinations" in args:
                had = {d["id"] for d in shared.load()}
            res = await handler(Request(request.method, args))
            if request.method == "POST":
                p.keep_name()
            if had:
                left = {d["id"] for d in shared.load()}
                self._dests_gone(had - left, p)
                if not left:
                    await self._last_dest_gone(res)
        except Exception as e:
            if type(e).__name__ != "ServerError":
                log.exception("[pushraker] %s", path)
                return web.json_response({"error": {"message": str(e)}},
                                         status=500)
            return web.json_response({"error": {"message": str(e)}},
                                     status=getattr(e, "status_code", 400))
        if kw.get("wrap_result") is False:
            return web.Response(text=str(res), content_type="text/html")
        return web.json_response({"result": res}, dumps=_dumps)


def _dumps(obj: Any) -> str:
    return json.dumps(obj, default=str)


def in_docker() -> bool:
    """Running in pushraker's Docker image (its Dockerfile sets this):
    there the port is the docker run command's to set."""
    return os.environ.get("PUSHRAKER_DOCKER") == "1"


def open_at(bind: str, port: int) -> str:
    """Where to open the page, said at the start. Listening on every
    address (0.0.0.0) isn't one that opens."""
    where = "<this computer's address>" if bind in ("", "0.0.0.0", "::") \
        else f"[{bind}]" if ":" in bind else bind
    return f"http://{where}:{port}/"


def forget_password(data_dir: str) -> str:
    """Pushraker's own password, forgotten by its owner: taken out of the
    settings while Pushraker is stopped. What to say; SystemExit: it can't
    be done."""
    if not os.path.isfile(os.path.join(data_dir, "standalone.json")):
        raise SystemExit(f"No Pushraker settings in {data_dir}")
    host = Host(data_dir)
    if not host.conf.get("password"):
        return "Pushraker has no password."
    try:
        with socket.create_connection(("127.0.0.1", int(host.conf["port"])),
                                      2.):
            # (it would write the password back)
            raise SystemExit("Stop Pushraker first, then run this again.")
    except OSError:
        pass
    host.conf["password"] = None
    # (whoever is logged in isn't any more)
    host.conf["secret"] = secrets.token_hex(32)
    try:
        host.save()
    except OSError as e:
        raise SystemExit(f"{host.path} can't be written: {e}")
    return "The password was removed. Start Pushraker again."


def old_tornado() -> str:
    """What to say of a Tornado older than TORNADO ("" when it isn't):
    installed by hand, or left by 0.5.0b2's own update (pip brings the right
    one with pushraker[standalone], which it didn't ask for)."""
    import tornado
    if tuple(tornado.version_info[:3]) >= TORNADO:
        return ""
    return (f"Tornado {tornado.version} is older than Pushraker needs "
            f"({'.'.join(map(str, TORNADO))}): some connections may fail or "
            f"never end. To update it: {sys.executable} -m pip install "
            "--upgrade tornado")


def run(data_dir: str, port: Optional[int] = None,
        bind: str = "0.0.0.0") -> None:
    # glibc keeping less freed memory (resources.lean_malloc)
    resources.lean_malloc()
    hostlog.setup(data_dir)
    old = old_tornado()
    if old:
        log.warning("[pushraker] %s", old)
    host = Host(data_dir, port)
    try:
        host.save()
    except OSError as e:
        # A full or read-only disk: every printer's notifications still go
        # out with the settings that are there
        log.error("[pushraker] %s can't be written (%s): started with the "
                  "settings as they are", host.path, e)
    host.bind = bind

    def _end_by(seconds: float) -> None:
        """Ended by then, whatever still keeps a thread (a name that is
        being looked up can't be stopped): Docker kills after 10 seconds.
        What is written is written whole or not at all."""
        def end() -> None:
            time.sleep(seconds)
            log.info("[pushraker] stopped, with something still under way")
            logging.shutdown()
            os._exit(0)
        threading.Thread(target=end, name="stop", daemon=True).start()

    async def main() -> None:
        import signal
        host.runner = web.AppRunner(host.app())
        await host.runner.setup()
        host.site = web.TCPSite(host.runner, bind, int(host.conf["port"]))
        try:
            await host.site.start()
        except OSError as e:
            await host.runner.cleanup()
            if e.errno != errno.EADDRINUSE:
                raise SystemExit(
                    f"Pushraker can't listen on {bind or 'any address'}, "
                    f"port {host.conf['port']}: {e.strerror or e}")
            raise SystemExit(
                f"Port {host.conf['port']} is in use. If Pushraker is running "
                "already, open its page or stop it first. To start another "
                "one, add --port and another number.")
        print(f"Open {open_at(bind, int(host.conf['port']))}\n"
              f"Pushraker {__version__}, data: {host.data_dir}", flush=True)
        # (a Pushraker that wasn't compiled when it was installed is compiled
        # by this start, 40 MB; on a printer: component_init)
        resources.trim_aside()
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop.set)
            except NotImplementedError:   # Windows
                pass
        try:
            await stop.wait()
            _end_by(STOP_WITHIN)
        finally:
            await host.runner.cleanup()

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass


ICON_LINK = """<link rel="icon" href="data:image/svg+xml,%3Csvg version='1.1' id='Art' xmlns='http://www.w3.org/2000/svg' xmlns:xlink='http://www.w3.org/1999/xlink' x='0px' y='0px'%0A%09 viewBox='13 2 44 44' style='enable-background:new 0 0 128 128;' xml:space='preserve'%3E%3Cpath style='fill:%23FD774D;' d='M59.33,103.7c-0.45,2.26-2.28,11.09-3.3,12.27c-0.79,0.92-3.18,2.16-5.4,2.59%0A%09c-1.73,0.33-3.53,0.23-4.64,0.81c-1.41,0.74-2.57,2.3-2.42,3.6c0.12,1.06,2.49,1.17,4.63,1.27c4.25,0.18,11.87-0.21,13.68-0.67%0A%09c1.46-0.37,2.62-0.62,2.71-2.34c0.09-1.63-1.23-1.92-1.23-3.42c0-1.51,3.04-12.6,3.04-12.6L59.33,103.7z'/%3E%3Cpath style='fill:%23FD774D;' d='M81.94,102.03c0,0,2.84,5.24,3.92,7.92c0.35,0.87,0.67,2.02,0.63,3.28%0A%09c-0.05,1.45-0.88,2.83-2.77,3.92c-1.89,1.09-3.85,1.68-4.78,1.81c-1.18,0.17-1.74,1.01-1.68,1.89c0.08,1.22,1.18,1.12,2.23,1.16%0A%09c1.58,0.05,7.68,0.06,9.4-0.58c0.67-0.25,3.36-1.86,5.14-3.91c1.58-1.81,2.31-4.05,2.26-4.76c-0.17-2.23-2.1-3.04-2.94-3.49%0A%09c-1.81-0.97-5.82-10.06-5.82-10.06L81.94,102.03z'/%3E%3Cpath style='fill:%23F1F6F7;' d='M32.41,6.2c0,0,7.01-2.35,12.95,0s12.44,8.69,12.82,16.82c0.38,8.13-2.67,12.71-2.41,18.17%0A%09c0.25,5.46,0.89,9.15,2.03,10.29s4.07,3.69,4.07,3.69s9.95-0.61,10.96-0.4c1,0.21,4.33,1.9,4.33,1.9s9.4,4.86,10.56,5.54%0A%09c1.16,0.69,8.61,4.38,10.03,4.49s8.77,0.84,11.2,0.32c2.43-0.53-7.99,14.47-7.99,14.47s-7.34,16.07-24.81,18.17%0A%09c-17.47,2.1-19.8-0.58-21.78-2.21c-1.98-1.63-20.33-19.25-20.69-31.53s9.06-21.58,10.61-28.13s1.93-11.41-2.34-13.4%0A%09s-6.61-1.58-7.64-1.93c-1.03-0.34-4.4-3.3-4.4-3.3L32.41,6.2z'/%3E%3Cpath style='fill:%23B4B5B7;' d='M30.34,6.81c0,0,7.34-5.87,18.77-0.25c5.54,2.72,9.3,8.91,9.78,17.72%0A%09c0.38,6.86-2.12,10.73-1.98,19.27c0.12,7.74,5.42,10.31,5.42,10.31s2.93-0.8,7.86-0.13c2.81,0.38,7.39,2.84,7.23,3.08%0A%09c-0.1,0.14-5.09-1.37-7.59-1.45c-5.06-0.16-7.7,0.1-12.29,1.95c-2.04,0.82-3.48,1.83-3.7,1.65c-0.27-0.22,0.33-1.1,0.95-1.67%0A%09c1.4-1.29,3.43-2.09,4.04-2.39c0.17-0.08-1.2-1.19-2.3-2.96c-1.02-1.64-2.26-4.11-2.18-8.89c0.15-8.76,3.57-14.02,1.82-22.48%0A%09c-1.53-7.38-6.63-13.66-14.99-14.39C34.36,5.57,30.76,8.9,30.76,8.9L30.34,6.81z'/%3E%3Cpath style='fill:%23302F2F;' d='M39.9,9.85c-1.17-0.06-2.23,0.91-2.3,2.87c-0.06,1.8,1.04,2.74,2.17,2.74c1.29,0,2.21-1.26,2.24-2.71%0A%09C42.04,10.96,41.25,9.93,39.9,9.85z'/%3E%3Cpath style='fill:%23FFFFFF;' d='M46.57,15.47c0.51,0.75-0.22,1.86-2.55,3.25c-2.52,1.5-3.72,1.64-4.03,1.1%0A%09c-1.07-1.83,0.53-3.47,2.17-4.41C43.92,14.4,45.85,14.4,46.57,15.47z'/%3E%3Cpath style='fill:%23FFFFFF;' d='M52.17,64.68c-0.99,2.96-1.09,7.07-0.05,8.81c1.04,1.73,2.99,1.96,3.86,0.84%0A%09c1.22-1.59,2.75-5.57,3.63-6.53c0.88-0.95,3.44-2.75,9.2-4.31c5.76-1.57,9.73-2.29,10.27-2.44c0.53-0.15,1.11-0.84,0.15-1.68%0A%09c-0.95-0.84-5.92-2.26-8.1-2.41c-2.68-0.19-5.53-0.26-8.39,0.38C60.11,57.93,53.42,60.93,52.17,64.68z'/%3E%3Cpath style='fill:%23B4B5B7;' d='M86.98,61.81c-0.09,0.16,0.84,0.96,2.7,2.12c1.82,1.14,7.55,4.39,10.15,4.44%0A%09c1.99,0.04,5.04,0.08,5.57,0.2c0.67,0.15,0.82,0.71,0.67,1.15c-0.15,0.45-1.76,3.46-4.16,5.61c-2.94,2.63-6.31,3.71-6.35,3.9%0A%09c-0.04,0.19,2.15,0.85,2.67,0.93s0.97,0.52,0.59,1.08c-0.37,0.56-3.49,3.16-6.35,4.42s-7.22,2.94-11.17,3.17%0A%09c-5.14,0.29-10.99-0.2-15.69-1.82c-4.71-1.62-9.64-4.21-12.97-8.51c-3.04-3.92-3.04-8.16-3.03-10.07c0.02-3.24,1.64-6.13,1.92-6.63%0A%09c0.42-0.73,0.59-1.33-0.29-1.07c-0.88,0.26-3.98,2.42-4.62,7.25c-0.55,4.09,0.38,7.97,2.31,11.04c2.62,4.16,6.78,7.29,11.84,10.29%0A%09c4.68,2.78,7.39,3.96,8.64,4.56c1.24,0.6,2.73,2.13,0.44,3.94c-2.29,1.81-10.06,0.98-13.07-0.86c-3.01-1.85-9.35-6.84-15.1-15.16%0A%09c-4.08-5.91-6.94-11.97-6.94-17.89c0-5.78,3.11-10.95,6.02-16.59c3.08-5.95,7.43-13.92,4.76-19.95c-1.97-4.46-7.78-4.33-10.28-5.02%0A%09c-2.53-0.7-4.66-2.35-4.66-2.35l-0.84,2.74c0,0,3.36,1.04,5.24,1.51c3.22,0.79,7.16,0.69,8.43,3.66c1.58,3.68,0.69,8.1-4.08,17.4%0A%09C35,53.8,32.28,58.36,32.34,64.2c0.07,7.43,3.32,14.63,9.89,23.02s8.8,9.5,9.61,10.51s2.6,5.66,4.75,7.68%0A%09c3.8,3.56,8.25,3.66,10.68,2.75s4.58-4.36,4.58-4.36s5.21,0.55,8.14,0.14c2.93-0.4,8.69-1.34,14.78-6.71%0A%09c5.81-5.12,9.13-14.64,9.13-14.64s8.45-13.11,9.26-15.73s-1.41-2.33-2.72-2.02c-0.82,0.19-5.62,1.1-10.15,1.39%0A%09C98.27,66.36,87.04,61.7,86.98,61.81z'/%3E%3Cpath style='fill:%23FE6011;' d='M33.15,13.85c0,0,0.01-3.73-0.18-5.33c-0.22-1.9-0.61-2.4-1.36-2.72c-0.91-0.39-3.05,0-4,2.35%0A%09c-0.69,1.68-2.05,4.17-2.38,4.55c-0.33,0.38-1.87,0.89-4.1,1.45c-2.67,0.67-4.13,0.94-4.98,1.61c-1.13,0.88-1.8,2.74-1.4,4.01%0A%09c0.26,0.82,2.1,1.03,4.56,1.39c2.61,0.38,10.88,1.99,11.7,1.84s3.76-1.79,3.98-3.94C35.17,17.46,33.2,14.76,33.15,13.85z'/%3E%3C/svg%3E">"""

LOGIN_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Pushraker</title><!--icon--><style>
body{background:#1a1a1a;color:#e0e0e0;font-family:system-ui,sans-serif;
display:flex;align-items:center;justify-content:center;min-height:90vh;
margin:0 16px}form{background:#2d2d2d;padding:24px;border-radius:10px;
width:100%;max-width:320px}h1{color:#4fc3f7;font-size:22px;margin:0 0 16px}
input{width:100%;box-sizing:border-box;padding:9px;border-radius:6px;
border:1px solid #555;background:#1a1a1a;color:#e0e0e0;font-size:15px}
button{margin-top:12px;width:100%;padding:9px;border:0;border-radius:6px;
background:#2e7d32;color:#fff;font-size:15px;cursor:pointer}
.err{color:#e57373;font-size:14px}.fg{margin:14px 0 0;font-size:13px}
a{color:#4fc3f7}</style></head><body>
<form method="post" onsubmit="this.action=location.href"><h1>Pushraker</h1><!--err-->
<input type="password" name="password" placeholder="[[t:login.password]]" autofocus
autocomplete="current-password" aria-label="[[t:login.password.label]]">
<button>[[t:login.go]]</button>
<p class="fg"><a href="<!--forgot-->" target="_blank" rel="noopener">[[t:login.forgot]]</a></p></form></body></html>"""

# The login page gets the same tab icon as the others
LOGIN_HTML = LOGIN_HTML.replace("<!--icon-->", ICON_LINK).replace(
    "<!--forgot-->", extensions.docs_address(
        "docs/tailscale.md#forgotten-password"))

# The printers page: the Pushraker tab (standalone/home.html), with the
# printer settings page's own styles put in, so every page looks the same
# (docs/design.md: one look everywhere)
_HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(_HERE, "home.html"), encoding="utf-8") as _f:
    INDEX_HTML = extensions.docs_links(_f.read())
with open(os.path.join(_HERE, "..", "web", "index.html"),
          encoding="utf-8") as _f:
    _page = _f.read()
_STYLE = _page[_page.index("<style>"):_page.index("</style>") + 8]
# The Pushraker panels (printers, plugins, port, password) in every
# printer's page, so one Save & Apply covers them and every printer
_HOME_STYLE = INDEX_HTML[INDEX_HTML.index("<style>"):
                         INDEX_HTML.index("</style>") + 8]
_HOME_PANELS = INDEX_HTML[INDEX_HTML.index("<!--panels-->"):
                          INDEX_HTML.index("<!--/panels-->")]
_HOME_MODALS = INDEX_HTML[INDEX_HTML.index("<!--modals-->"):
                          INDEX_HTML.index("<!--/modals-->")]
# ...and their texts filled in, (what they were made from, the panels, the
# boxes): kept until the language or its file changes
_home_made: Optional[Tuple[Any, str, str]] = None


def _home_parts(args: Dict[str, Any]) -> Tuple[str, str]:
    """The panels and their boxes in this Pushraker's language, or the one
    the page's address asks for."""
    global _home_made
    code = i18n.by_argument(args) or i18n.language()
    state = i18n.state(code)
    had = _home_made
    if had is None or had[0] != state:
        had = _home_made = (state, i18n.fill(_HOME_PANELS, code),
                            i18n.fill(_HOME_MODALS, code))
    return had[1], had[2]


_s = INDEX_HTML.rindex("<script>")
_HOME_SCRIPT = INDEX_HTML[_s:INDEX_HTML.index("</script>", _s) + 9]
# Onboarding's script (the printer page's one copy), for the home page
# shown on its own (no printers yet: Restore adds them)
_ONBOARD = _page[_page.index("<!--onboard-->"):
                 _page.index("<!--/onboard-->") + len("<!--/onboard-->")]
INDEX_HTML = INDEX_HTML[:_s] + _ONBOARD + "\n" + INDEX_HTML[_s:]
INDEX_HTML = INDEX_HTML.replace("<!--icon-->", ICON_LINK, 1).replace(
    "<!--styles: the printer settings page's own, put in by the host (one "
    "look everywhere, docs/design.md)-->", _STYLE, 1)
# The printer page's text isn't needed again here (2.4 MB: each printer's
# page is read by its component, component._ep_page)
del _page, _STYLE, _ONBOARD
