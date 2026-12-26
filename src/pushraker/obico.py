# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Obico plugin at work (plugins/obico reads the server; this decides
when, and what to tell).

LINK is one for the whole of Pushraker: one Obico server has every printer,
so one request answers for all of them. It asks every PRINTING seconds
while one of the printers it knows prints, every IDLE otherwise, and not at
all without the plugin, a server and a token.

Each printer has a Watch: which of Obico's printers it is, what was already
told (kept on disk, so a restart neither repeats nor forgets), and the two
notifications: print_failure and obico_unwatched. When Obico itself pauses
the print, there is one notification: Print paused, with Obico as the
reason; Possible print failure in its place when Print paused goes
nowhere."""

from __future__ import annotations

import asyncio
import contextvars
import functools
import ipaddress
import json
import logging
import os
import re
import socket
import struct
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import diskroom, extensions, i18n, lowprio
from .discover import netloc

ID = "obico"
# What the plugin page does that can bring the plugin, or take it away
CHANGES = ("install", "remove", "update", "version", "release", "revert",
           "repo", "upload", "enable")
FAILURE, UNWATCHED = ROWS = ("print_failure", "obico_unwatched")
PRINTING, IDLE = 5., 60.
# No answer: less and less often, up to this
AWAY = (60., 600.)          # while printing, otherwise
REFUSED = 300.              # a wrong token or address: until it is changed
TIMEOUT = 10.
# Print paused waits this long at most to hear whether it was Obico
PAUSE_TIMEOUT = 2.
PICTURE_TIMEOUT = 5.
# Obico said that it paused the print: this long for the printer's pause to
# arrive, before Possible print failure is sent in its place
PAUSE_WAIT = 15.
# An alert this soon after Obico's pause is that pause's own (Obico waits
# 90 s between two alerts)
SAME_ALERT = 60.
# Not watching, and the same reason for it, for this long: told
UNWATCHED_FOR = 60.
# No usable answer from Obico during a print, for this long: told too
UNREACHED_FOR = 300.
# Values are known for so long after an answer (seconds, or intervals)
KNOWN = (30., 2.5)

POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pushraker-obico",
                          initializer=lowprio.lower_this_thread)


def plugin() -> Any:
    """The plugin's module, or None where it isn't installed."""
    reg = extensions.REGISTRY
    return reg.module(ID) if reg.installed(ID) else None


def private() -> List[str]:
    """What no log or diagnostics file may show: the token, and the
    server's name."""
    try:
        reg = extensions.REGISTRY
        server = str((reg.options(ID) or {}).get("server") or "")
        host = server.partition("://")[2].rsplit(":", 1)[0].strip("[]")
        return [x for x in (reg.secret(ID, "token"), host)
                if len(x) >= 6 and x not in ("localhost", "127.0.0.1", DOCKER_HOST)]
    except Exception:
        return []


class Link:
    """The server and its last answer, for every printer here."""

    def __init__(self) -> None:
        self.watches: List["Watch"] = []
        self.server = self.token = self.same = ""
        self.choices: Dict[str, Any] = {}
        self._forget()
        self._task: Optional["asyncio.Task[None]"] = None
        self._wake: Optional[asyncio.Event] = None
        self._asked = 0         # requests, by when they were made
        # Standalone: Pushraker's own address on the network, as set in
        # Pushraker › General ("": not set). None: on a printer
        self.own: Optional[Callable[[], str]] = None

    def _forget(self) -> None:
        self.rows: List[Dict[str, Any]] = []
        self.at: Optional[float] = None         # the last answer (monotonic)
        self.trouble: Any = None                # why there is none since
        self.fails = 0
        self.hold = 0.          # no request before (monotonic)
        self._applied = 0

    # -- which printers, and when to ask --

    def attach(self, w: "Watch") -> None:
        if w not in self.watches:
            self.watches.append(w)
        # (standalone's log says which printer a line is about: each one's
        # own is kept, and the link's own requests are no printer's)
        w.context = contextvars.copy_context()
        if self._task is None or self._task.done() or \
                self._task.get_loop() is not asyncio.get_running_loop():
            self._wake = asyncio.Event()
            self._task = contextvars.Context().run(
                asyncio.get_running_loop().create_task, self._run())
        else:
            self.poke()

    def detach(self, w: "Watch") -> None:
        if w in self.watches:
            self.watches.remove(w)
            if w._timer is not None and \
                    not w._timer.get_loop().is_closed():
                w._timer.cancel()
        if not self.watches and self._task is not None:
            task, self._task = self._task, None
            if not task.get_loop().is_closed():
                task.cancel()

    def poke(self) -> None:
        """Look now (a print began, a setting changed)."""
        if self._wake is not None and self._task is not None \
                and not self._task.done():
            self._wake.set()

    @property
    def on(self) -> bool:
        return bool(self.server and self.token)

    def printing(self) -> bool:
        return any(w.busy() and self.row_of(w) is not None or
                   w.busy() and self.at is None for w in self.watches)

    def every(self) -> float:
        return PRINTING if self.printing() else IDLE

    def pause(self) -> Optional[float]:
        """Seconds to the next request; None: until something changes."""
        if not self.on:
            return None
        left = self.hold - time.monotonic()
        if left > 0:
            return left
        if self.trouble is None:
            return self.every()
        if self.trouble.kind in ("token", "address"):
            return REFUSED
        most = AWAY[0] if self.printing() else AWAY[1]
        return min(most, self.every() * 2. ** min(self.fails, 8))

    async def _run(self) -> None:
        wake = self._wake
        assert wake is not None
        await self.refresh()
        while True:
            try:
                if self.on and self.hold <= time.monotonic():
                    await self.look()
                wait = self.pause()
            except Exception as e:
                logging.warning("[pushraker] Obico: %s", i18n.in_english(e))
                wait = AWAY[1]
            try:
                await asyncio.wait_for(wake.wait(), wait)
            except asyncio.TimeoutError:
                pass
            wake.clear()

    async def refresh(self) -> None:
        """The plugin's settings as they are now (it can be gone)."""
        def read() -> Tuple[str, str, Dict[str, Any], str]:
            if plugin() is None:
                return "", "", {}, ""
            reg = extensions.REGISTRY
            o = reg.options(ID)
            said = o.get("printers")
            return (str(o.get("server") or ""), reg.secret(ID, "token"),
                    dict(said) if isinstance(said, dict) else {},
                    str(o.get("same") or ""))
        # (not on POOL: a server that holds its threads up would hold up
        # the save that changes it)
        server, token, choices, self.same = await lowprio.run(read)
        if (server, token) != (self.server, self.token):
            self.server, self.token = server, token
            self._forget()
            # (a request still out was the other server's)
            self._applied = self._asked
        self.choices = choices
        for w in list(self.watches):
            w.linked()

    async def changed(self) -> None:
        """A setting saved, or the plugin installed or removed: used at
        once, and the server asked, so that the page can say how it went."""
        await self.refresh()
        if self.on:
            await self.look()
        self.poke()

    # -- asking --

    async def look(self, timeout: float = TIMEOUT) -> bool:
        """One request. Whether it was answered."""
        mod = plugin()
        if mod is None or not self.on or self.hold > time.monotonic():
            return False
        self._asked += 1
        mine, server = self._asked, self.server
        rows, trouble = [], None
        try:
            # (the plugin's own limit can't see a server that sends its
            # headers a letter at a time)
            rows = await asyncio.wait_for(
                asyncio.get_running_loop().run_in_executor(
                    POOL, mod.look, server, self.token, timeout), timeout + 1)
        except mod.Trouble as e:
            trouble = e
        except asyncio.TimeoutError:
            trouble = mod.Trouble("away", getattr(mod, "silent", mod._odd)(
                server.partition("://")[2]))
        except Exception as e:
            logging.warning("[pushraker] Obico: %s", type(e).__name__)
            trouble = mod.Trouble("answer", mod._odd(server))
        if mine <= self._applied:
            # Another server's, or older than what is here by now
            return self.trouble is None
        self._applied = mine
        if trouble is not None:
            if self.trouble is None or self.trouble.kind != trouble.kind:
                # (once for each kind of trouble, not at every try)
                logging.info("[pushraker] Obico: %s",
                             i18n.in_english(trouble))
            self.trouble = trouble
            self.fails += 1
            for w in list(self.watches):
                w.context.run(w.unreached)
            if trouble.hold:
                self.hold = time.monotonic() + trouble.hold
            return False
        if self.trouble is not None:
            logging.info("[pushraker] Obico: answering again")
        for r in rows:
            r["url"] = self.outside(r["url"])
        await self._adopt(rows)
        if server != self.server:
            return False
        self.rows, self.trouble, self.fails = rows, None, 0
        self.at = time.monotonic()
        for w in list(self.watches):
            try:
                w.context.run(w.seen)
            except Exception:
                logging.exception("[pushraker] Obico: %s", w.name())
        return True

    def known(self) -> bool:
        """Whether the last answer still says how things are."""
        return self.on and self.at is not None and (
            self.trouble is None or self.trouble.kind not in (
                "token", "address")) and \
            time.monotonic() - self.at <= max(KNOWN[0],
                                              KNOWN[1] * self.every())

    # -- which of Obico's printers is which --

    def row_of(self, w: "Watch") -> Optional[Dict[str, Any]]:
        """The one chosen for this printer in the plugin's Settings, or
        None (Not in Obico, as every printer starts)."""
        said = self.choices.get(w.key())
        return next((r for r in self.rows if r["id"] == said), None)

    async def _adopt(self, rows: List[Dict[str, Any]]) -> None:
        """Version 1.0 matched printers by itself: what it matched is that
        printer's choice from now on. Once for each printer."""
        moved = {}
        for w in self.watches:
            kept = w.kept()
            if kept and not kept.get("asked"):
                got = next((r["id"] for r in rows if kept.get("of")
                            == f"{self.server} {r['id']}"), None)
                if got and w.key() not in self.choices:
                    moved[w.key()] = got
                w.keep(asked=True)
        if moved:
            await lowprio.run(extensions.REGISTRY.set_option, ID, "printers",
                              moved)
            self.choices.update(moved)
            for w in self.watches:
                w.linked()

    # -- the plugin's Settings --

    def status(self) -> Dict[str, Any]:
        """How the connection stands, for the page: ok (None: not asked
        yet, or not set up), text."""
        if not self.server:
            return {"ok": None, "text": ""}
        if not self.token:
            return {"ok": False, "text": i18n.t("srv.obico.no_token")}
        if self.trouble is not None:
            return {"ok": False, "text": str(self.trouble)}
        if self.at is None:
            return {"ok": None, "text": ""}
        return {"ok": True, "text": i18n.t("srv.obico.connected")}

    def describe(self, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """The plugin list (Registry.overview) with, for Obico, how the
        connection stands and the printers to associate."""
        for x in rows:
            if x.get("id") != ID or not x.get("installed") or \
                    x.get("enabled") is False:
                continue
            x["status"] = self.status()
            for o in x.get("options") or []:
                if o.get("id") == "server" and self.own is not None:
                    # "Same computer as Pushraker": its address, when the
                    # page was opened by one that only works here
                    o["own"] = _address(self.own())
                    o["same"] = bool(self.same)
                if o.get("type") == "printers":
                    o["choices"] = [{"id": r["id"], "name": r["name"]}
                                    for r in self.rows]
                    o["printers"] = sorted((
                        {"id": w.key(), "name": w.name(),
                         "said": self.choices.get(w.key()) or ""}
                        for w in self.watches),
                        key=lambda p: p["name"].lower())
        return rows

    def outside(self, url: str) -> str:
        """A page of Obico's as a phone opens it. Where Pushraker reaches
        Obico by a name that only its own computer (or Docker) knows: by
        that computer's address on the network; "" while it isn't known."""
        at = urllib.parse.urlsplit(url)
        if not only_here(at.hostname or ""):
            return url
        for host in (self.same, self.own() if self.own else ""):
            if host and not only_here(host):
                return urllib.parse.urlunsplit(at._replace(
                    netloc=netloc(host) + (f":{at.port}" if at.port else "")))
        return ""


# ---- Settings › Connect ----------------------------------------------------

PORT = 3334
DOCKER_HOST = "host.docker.internal"
CONNECT_TIMEOUT = 6.


def _address(host: str) -> str:
    return f"http://{netloc(host)}:{PORT}" if host and not only_here(host) \
        else ""


def only_here(host: str) -> bool:
    """A name or address that means something only on this computer, or in
    its Docker."""
    host = host.strip("[]").lower()
    if host in ("", "localhost", DOCKER_HOST) or host == gateway():
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or ip.is_unspecified
    except ValueError:
        return False


def in_docker() -> bool:
    return os.path.exists("/.dockerenv") or \
        os.path.exists("/run/.containerenv")


@functools.lru_cache(maxsize=None)
def gateway() -> str:
    """In Docker: the computer that the container runs on, as the
    container's network has it. Never elsewhere (it is the router)."""
    if not in_docker():
        return ""
    try:
        with open("/proc/net/route", encoding="ascii") as f:
            for line in f.readlines()[1:]:
                p = line.split()
                if p[1] == "00000000" and int(p[3], 16) & 2:
                    return socket.inet_ntoa(struct.pack("<L", int(p[2], 16)))
    except (OSError, ValueError, IndexError):
        pass
    return ""


def on_network(host: str) -> bool:
    """An address of the local network (or Tailscale's), or a name for one:
    the token goes to nothing further away by itself. Blocking."""
    host = host.strip("[]")
    try:
        found = [host] if re.fullmatch(r"[0-9.]+|[0-9A-Fa-f:]*:[0-9A-Fa-f:.]*",
                                       host) else [
            str(x[4][0]) for x in socket.getaddrinfo(host, PORT)]
        ips = [ipaddress.ip_address(x.split("%")[0]) for x in found]
    except (OSError, ValueError, UnicodeError):
        return False
    shared = ipaddress.ip_network("100.64.0.0/10")
    return bool(ips) and all(ip.is_private or ip.is_link_local or (
        ip.version == 4 and ip in shared) for ip in ips)


def own_addresses(page_host: str, own: str) -> List[str]:
    """Where an Obico on this computer can be, in the order it is tried:
    the address that the page was opened by, the one Pushraker is set to,
    then the ways that work only from here. Blocking."""
    out = [h for h in (page_host, own)
           if h and not only_here(h) and on_network(h)]
    if in_docker():
        out += [DOCKER_HOST, gateway()]
    out.append("localhost")
    return [f"http://{netloc(h)}:{PORT}" for h in dict.fromkeys(out) if h]


async def connect(args: Dict[str, Any]) -> Dict[str, Any]:
    """Connect (and Reconnect): what is typed tried at once, and kept when
    it works. {"ok", "text"}: said beside the button; fields: what is wrong
    with one of the boxes, by its option."""
    reg, mod = extensions.REGISTRY, plugin()
    if mod is None:
        return {"ok": False, "text": i18n.t("srv.obico.off")}
    same = bool(args.get("same")) and LINK.own is not None
    page_host = str(args.get("page_host") or "")[:253].strip("[]")
    fields: Dict[str, str] = {}
    token, tries = "", []
    try:
        token = mod.clean_token(args.get("token"))
    except mod.Trouble as e:
        fields["token"] = str(e)
    try:
        if same:
            assert LINK.own is not None
            tries = await lowprio.run(own_addresses, page_host, LINK.own())
        else:
            tries = [mod.origin(args.get("server"))]
    except mod.Trouble as e:
        fields["server"] = str(e)
    # (as the boxes stand: the server first)
    if fields:
        return {"ok": False, "fields": fields,
                "text": fields.get("server") or fields["token"]}
    if not token:
        # The one that is stored: only for the server it was entered for
        token = await lowprio.run(reg.secret, ID, "token")
        tries = [t for t in tries if t == LINK.server]
        if not token or not tries:
            text = i18n.t("srv.obico.type_token")
            return {"ok": False, "text": text, "fields": {"token": text}}
    first: Any = None
    for server in tries:
        try:
            rows = await asyncio.wait_for(
                asyncio.get_running_loop().run_in_executor(
                    POOL, mod.look, server, token, CONNECT_TIMEOUT),
                CONNECT_TIMEOUT + 1)
        except mod.Trouble as e:
            first = first or str(e)
            if e.kind in ("token", "busy"):
                first = str(e)      # (this is Obico: no need to look on)
                break
            continue
        except asyncio.TimeoutError:
            first = first or getattr(mod, "silent", mod._odd)(
                server.partition("://")[2])
            continue
        await lowprio.run(_store, server, token,
                          page_host if same and page_host else same, rows)
        await LINK.changed()
        return LINK.status()
    return {"ok": False, "text": str(first)}


def _store(server: str, token: str, same: Any,
           rows: List[Dict[str, Any]]) -> None:
    """A connection that works. The same Obico by another address keeps
    which printer is which."""
    reg = extensions.REGISTRY
    names = {r["id"]: r["name"] for r in rows}
    moved = server != LINK.server and LINK.rows and all(
        names.get(r["id"]) == r["name"] for r in LINK.rows)
    said = dict(LINK.choices)
    reg.set_option(ID, "server", server)
    reg.set_option(ID, "token", token)
    if "same" in reg.options(ID):       # (not in version 1.0)
        reg.set_option(ID, "same", str(same if isinstance(same, str)
                                       else "yes" if same else ""))
    if moved and said:
        reg.set_option(ID, "printers", said)


async def gone(pid: str) -> None:
    """A printer removed: which of Obico's it was goes with it."""
    reg = extensions.REGISTRY
    said = (reg.options(ID) or {}).get("printers")
    if isinstance(said, dict) and pid in said:
        try:
            await lowprio.run(reg.set_option, ID, "printers", {pid: ""})
            await LINK.refresh()
        except Exception as e:
            logging.warning("[pushraker] Obico: %s", i18n.in_english(e))


LINK = Link()


class Watch:
    """One printer here (c: its component) and what Obico says of it.
    path: what was told already."""

    def __init__(self, c: Any, path: str) -> None:
        self.c = c
        self.path = path
        self.context = contextvars.copy_context()
        self._kept: Optional[Dict[str, Any]] = None
        self._waits = False         # for the printer's pause (_paused_by)
        self._why = ""              # not watching: why, since when, and
        self._since: Optional[float] = None         # the look before
        self._looked = 0.
        self._timer: Optional["asyncio.Task[None]"] = None

    def key(self) -> str:
        return str(getattr(self.c, "printer_key", "") or "printer")

    # Its name as the page has it (standalone; else the component's)
    shown: Optional[Callable[[], str]] = None

    def name(self) -> str:
        if self.shown is not None:
            return str(self.shown())
        return str((getattr(self.c, "settings", None) or {}).get("name")
                   or self.c.name)

    def busy(self) -> bool:
        return self.c._ps_state() in ("printing", "paused")

    def here(self) -> bool:
        """This printer is associated with one of Obico's (its
        notifications are shown)."""
        return LINK.on and LINK.choices.get(self.key()) not in (
            None, "", "none")

    def linked(self) -> None:
        env = getattr(self.c, "env", None)
        if env is not None:
            self.rows(env.rows_missing)

    def rows(self, missing: Any) -> None:
        """The plugin's notifications, in or out of the ones this printer
        can't have."""
        (missing.difference_update if self.here() else missing.update)(ROWS)

    def row(self) -> Optional[Dict[str, Any]]:
        return LINK.row_of(self) if LINK.known() else None

    def values(self) -> Dict[str, Any]:
        """obico.*, for templates and conditions. What isn't known isn't
        there: a score is never 0 because the server is away."""
        r = self.row()
        if r is None:
            return {}
        out = {"score": r["score"], "alert": r["alert"],
               "watching": r["watching"], "printer": r["name"],
               "url": r["url"] or None}
        said = self.why(r)
        if said:
            out["reason"] = said
        return {k: v for k, v in out.items() if v is not None}

    @staticmethod
    def why(r: Dict[str, Any]) -> str:
        mod = plugin()
        return mod.why_text(r["why"], r["says"]) if mod is not None else ""

    # -- what was told --

    def kept(self) -> Dict[str, Any]:
        if self._kept is None:
            try:
                with open(self.path, encoding="utf-8") as f:
                    got = json.load(f)
                self._kept = got if isinstance(got, dict) else {}
            except (OSError, ValueError):
                self._kept = {}
        return self._kept

    def keep(self, **now: Any) -> None:
        kept = self.kept()
        if all(kept.get(k) == v for k, v in now.items()):
            return
        kept.update(now)
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(kept, f)
            os.replace(self.path + ".tmp", self.path)
        except OSError as e:
            logging.warning("[pushraker] can't save %s: %s", self.path,
                            i18n.in_english(e))

    # -- after each answer --

    def seen(self) -> None:
        r = LINK.row_of(self)
        if r is None:
            self._since = None
            return
        of = f"{LINK.server} {r['id']}"
        kept = self.kept()
        if kept.get("of") != of:
            # The first look at this printer: what is there already is old
            self.keep(of=of, asked=True, print=r["print"], alert=r["alerted"],
                      pause=r["paused"])
        elif r["alerted"] and not self._waits and self._newer(r, "alert"):
            self._alert(r)
        self._unwatched(r)

    def _newer(self, r: Dict[str, Any], what: str) -> bool:
        """An alert or a pause that wasn't there at the last look."""
        at = r["alerted" if what == "alert" else "paused"]
        was = self.kept().get(what)
        return bool(at) and (not was or at > was or (
            at != was and r["print"] != self.kept().get("print")))

    def _done(self, r: Dict[str, Any]) -> None:
        self.keep(print=r["print"], alert=r["alerted"], pause=r["paused"])

    def _alert(self, r: Dict[str, Any]) -> None:
        by_pause = r["paused"] and \
            0 <= r["alerted"] - r["paused"] < SAME_ALERT
        if by_pause and not self._newer(r, "pause"):
            self._done(r)           # (Print paused said it)
        elif not r["alert"]:
            # Answered in Obico before it was seen here: they know
            self._done(r)
        elif by_pause:
            self._waits = True
            self.c._spawn(self._paused_by(r))
        else:
            self._done(r)
            self.c._spawn(self.tell(r))

    async def _paused_by(self, r: Dict[str, Any]) -> None:
        """Obico alerted and paused the print: Print paused tells of it
        (paused, below), else Possible print failure."""
        try:
            # Until the printer's own pause was dealt with: it says so
            # itself when it knew that this was Obico's. One that went out
            # without that (Obico was too slow, or away) didn't say that
            # it is a failure: told then, after it
            end = time.monotonic() + PAUSE_WAIT
            while time.monotonic() < end and self._newer(r, "pause") and \
                    (self.c._pause_rec or {}).get("sent") is None:
                await asyncio.sleep(.25)
            if not self._newer(r, "pause"):
                self._done(r)
                return
            self._done(r)
            await self.tell(r, self.c._ps_state() == "paused")
        finally:
            self._waits = False

    async def paused(self) -> Optional[Dict[str, Any]]:
        """The print just paused: Obico's printer when it was Obico that
        paused it, else None. Never longer than PAUSE_TIMEOUT."""
        if not self.here() or LINK.at is None or LINK.row_of(self) is None:
            return None
        try:
            await asyncio.wait_for(LINK.look(PAUSE_TIMEOUT), PAUSE_TIMEOUT)
        except asyncio.TimeoutError:
            pass
        # (no answer now: the one before can have the pause already)
        r = LINK.row_of(self)
        if r is None or not r["paused"] or not self._newer(r, "pause"):
            return None
        self.keep(print=r["print"], pause=r["paused"])
        return r

    async def tell(self, r: Dict[str, Any], paused: bool = False) -> bool:
        """Possible print failure."""
        if FAILURE not in self.c.rows:
            return False
        path = await self._picture(r, FAILURE)
        file = str(self.c._status["print_stats"].get("filename") or "") \
            if self.busy() else ""
        return await self.c._send(
            FAILURE, self.c._title(FAILURE), file, filename=file,
            snapshot=path, snapshot_ready=bool(path),
            event={"score": r["score"], "paused": paused, "url": r["url"]})

    async def picture_in(self, r: Dict[str, Any], rid: str,
                         seconds: float) -> Optional[str]:
        """Obico's picture for a notification that waits no longer than
        this for it; None: the camera's."""
        task = asyncio.ensure_future(self._picture(r, rid))
        done, _ = await asyncio.wait({task}, timeout=max(0., seconds))
        if done:
            return task.result()
        # (too late: its file isn't left behind)
        task.add_done_callback(lambda t: None if t.cancelled()
                               else self.c._drop_picture(t.result()))
        return None

    async def _picture(self, r: Dict[str, Any], rid: str) -> Optional[str]:
        """Obico's own picture (what it saw, marked) in a file, or None:
        the printer's camera then. Not where another camera was chosen for
        this notification."""
        mod = plugin()
        if mod is None or not r["picture"] or \
                self.c.snapshot_urls.get(rid):
            return None

        def fetch() -> Optional[str]:
            data = mod.picture(LINK.server, r["picture"], PICTURE_TIMEOUT)
            if not data:
                return None
            path = os.path.join(diskroom.mkdtemp("pushraker_"),
                                "snapshot.jpg")
            with open(path, "wb") as f:
                f.write(data)
            return path
        try:
            return await asyncio.get_running_loop().run_in_executor(POOL,
                                                                    fetch)
        except Exception as e:
            logging.info("[pushraker] Obico's picture: %s",
                         i18n.in_english(e))
            return None

    def unreached(self) -> None:
        """Obico gave no usable answer: told once for a print, when it stays
        so for UNREACHED_FOR of it. (By its own clock: the requests get
        rare while a server is away.)"""
        if self.here() and self.c._ps_state() == "printing" and (
                self._timer is None or self._timer.done()):
            self._timer = asyncio.ensure_future(self._unreached())

    async def _unreached(self) -> None:
        job, since, at = self.c._print_id(), time.monotonic(), LINK.at
        step = max(.01, min(10., UNREACHED_FOR / 10.))
        while self.busy() and self.c._print_id() == job and self.here() \
                and LINK.trouble is not None and LINK.at == at and job \
                and self.kept().get("unwatched") != job:
            if time.monotonic() - since >= UNREACHED_FOR and \
                    self.c._ps_state() == "printing":
                self._tell_unwatched(job, i18n.t(
                    "srv.obico.refused" if LINK.trouble.kind == "token"
                    else "srv.obico.unreached",
                    minutes=round(UNREACHED_FOR / 60.)), "")
                return
            await asyncio.sleep(step)

    def _tell_unwatched(self, job: str, reason: str, url: str) -> None:
        self.keep(unwatched=job)
        file = str(self.c._status["print_stats"].get("filename") or "")
        self.c._spawn(self.c._send(
            UNWATCHED, self.c._title(UNWATCHED), file, filename=file,
            event={"reason": reason, "url": url}))

    def _unwatched(self, r: Dict[str, Any]) -> None:
        """Obico isn't watching the print: told once for each, when the
        same reason has stood for UNWATCHED_FOR (a print that has only just
        started, an agent that connects again). Not while it is paused, nor
        before Obico knows of the print (unless it can't: the printer isn't
        connected to it)."""
        now, before = time.monotonic(), self._looked
        self._looked = now
        job = self.c._print_id()
        if self.c._ps_state() != "printing" or not job or \
                self.kept().get("unwatched") == job or \
                r["why"] in ("", "idle") or \
                r["print"] is None and r["why"] != "agent":
            self._since = None
            return
        if self._since is None or r["why"] != self._why or \
                now - before > UNWATCHED_FOR:
            self._why, self._since = r["why"], now
        if now - self._since < UNWATCHED_FOR:
            return
        self._tell_unwatched(job, self.why(r), r["url"])

def button(rid: str, event: Dict[str, Any], slots: Callable[[], List[Any]]
           ) -> Optional[List[Any]]:
    """The two notifications' buttons: the third opens the printer in
    Obico."""
    url = str(event.get("url") or "")
    if rid not in ROWS or not url:
        return None
    out = slots()
    out[2] = ("obico", "Obico", url)
    return [x for x in out if x]
