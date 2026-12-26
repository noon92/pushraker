# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Home Assistant plugin at work (plugins/home_assistant talks to the
MQTT broker; this decides what is sent, and when).

LINK is one for the whole of Pushraker: one connection for every printer.
It only ever publishes. Each printer has a Watch, which reads what
Pushraker knows of it anyway: nothing is asked of a printer for this.

A notification is given to it as it goes to its destinations (told), and
sent at once; nothing ever waits for the broker. One that couldn't be sent
within LATE seconds is dropped: an automation that runs minutes late is
worse than none. The values are looked at every LOOK seconds and sent when
they changed."""

from __future__ import annotations

import asyncio
import collections
import contextvars
import datetime
import hashlib
import json
import logging
import os
import secrets
import time
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

from . import __version__, compat, extensions, i18n, lowprio
from . import settings as cfgmod

ID = "home_assistant"
FILE = "home_assistant.json"    # beside the plugins: ids, what is out there
LOOK = 2.
# The values that move by themselves (progress, ETA): so often
EVERY = 30.
# A clock time that moved by less isn't sent again (seconds)
CLOCK_STEP = 60.
LATE = 60.
AWAY = (5., 300.)               # no connection: tried again after
REFUSED = 300.                  # a wrong login: until it is changed
CONNECT_TIMEOUT = 8.
TIDY_TIMEOUT = 5.
PICTURE_MAX = 4 * 1024 * 1024
TEXT_MAX = 250                  # Home Assistant: 255 letters for a value
MESSAGE_MAX = 4000


def plugin() -> Any:
    """The plugin's module, or None where it isn't installed or is off."""
    reg = extensions.REGISTRY
    return reg.module(ID) if reg.installed(ID) else None


def private() -> List[str]:
    """What no log or diagnostics file may show: the login, and the
    broker's name."""
    try:
        reg = extensions.REGISTRY
        o = reg.options(ID) or {}
        host = str(o.get("server") or "").partition("://")[2] \
            .rsplit(":", 1)[0].strip("[]")
        return [x for x in (reg.secret(ID, "password"),
                            str(o.get("user") or ""), host)
                if len(x) >= 6 and x not in ("localhost", "127.0.0.1",
                                             "homeassistant",
                                             "homeassistant.local")]
    except Exception:
        return []


def kinds() -> List[str]:
    """Every kind of notification there is, as an event's type."""
    return list(dict.fromkeys(
        [kind_of(r) for r in cfgmod.ROW_IDS] + ["custom"]))


def kind_of(rid: str) -> str:
    for start in ("custom_", "macro_", "progress_"):
        if rid.startswith(start):
            return start[:-1]
    return cfgmod.OPTION_KEYS.get(rid, rid)


class Link:
    """The broker, the connection to it, and what was sent."""

    def __init__(self) -> None:
        self.watches: List["Watch"] = []
        self.conf: Tuple[str, str, str, str] = ("", "", "", "")
        self.mod: Any = None
        # Turned off: what it was connected with (to take the printers
        # away, should it be uninstalled next)
        self._off: Optional[Tuple[Any, Tuple[str, str, str, str]]] = None
        self.client: Any = None
        self.trouble: Any = None        # why there is no connection
        self.fails = 0
        self._sent: Dict[str, str] = {}     # by topic: what is there
        self._events: Deque[List[Any]] = collections.deque(maxlen=200)
        self._task: Optional["asyncio.Task[None]"] = None
        self._wake: Optional[asyncio.Event] = None
        self._lock: Optional[asyncio.Lock] = None
        self._lock_loop: Any = None

    # -- the printers here --

    def attach(self, w: "Watch") -> None:
        if w not in self.watches:
            self.watches.append(w)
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
        if not self.watches and self._task is not None:
            # Pushraker stops: cut off, and the broker tells Home
            # Assistant that it is offline
            task, self._task = self._task, None
            if not task.get_loop().is_closed():
                task.cancel()
                if self.client is not None:
                    self.client.drop()
            self.client = None

    def poke(self) -> None:
        if self._wake is not None and self._task is not None \
                and not self._task.done():
            self._wake.set()

    @property
    def on(self) -> bool:
        server, user, password, _cert = self.conf
        return bool(self.mod and server and (password or not user))

    @property
    def connected(self) -> bool:
        return self.client is not None and not self.client.over.is_set()

    def _guard(self) -> asyncio.Lock:
        """One change of the connection at a time."""
        loop = asyncio.get_running_loop()
        if self._lock is None or self._lock_loop is not loop:
            self._lock, self._lock_loop = asyncio.Lock(), loop
        return self._lock

    # -- what is out there (kept, so that it can be taken away) --

    def _file(self) -> str:
        return os.path.join(str(extensions.REGISTRY.install_dir or ""), FILE)

    def _kept(self) -> Dict[str, Any]:
        """{"id": this install's own, random; "there": the printers that
        the broker has, "gone": those of them removed here}."""
        got = extensions.REGISTRY._read_json(FILE, {})
        if not isinstance(got.get("id"), str) or not got["id"]:
            got = {"id": secrets.token_hex(6)}
        for k in ("there", "gone"):
            if not isinstance(got.get(k), list):
                got[k] = []
        return got

    def _keep(self, kept: Dict[str, Any]) -> None:
        if extensions.REGISTRY._read_json(FILE, {}) != kept:
            extensions.REGISTRY._write_json(FILE, kept)

    @staticmethod
    def node(install: str, key: str) -> str:
        """A printer's id in the topics: it says nothing about it."""
        return hashlib.sha256(f"{install} {key}".encode()).hexdigest()[:12]

    # -- the settings --

    async def refresh(self) -> None:
        """The plugin's settings as they are now. Another broker, or the
        plugin uninstalled: the printers are taken off the old one first.
        Turned off: they stay in Home Assistant, unavailable."""
        def read() -> Tuple[Any, bool, Tuple[str, str, str, str]]:
            reg, mod = extensions.REGISTRY, plugin()
            if mod is None:
                return None, reg.installed(ID), ("", "", "", "")
            o = reg.options(ID)
            return mod, True, (
                str(o.get("server") or ""), str(o.get("user") or ""),
                reg.secret(ID, "password"), str(o.get("certificate") or ""))
        async with self._guard():
            mod, there, conf = await lowprio.run(read)
            if mod is None and not there and self._off is not None:
                # Turned off, and now uninstalled: off the broker it was
                # on (they stayed in Home Assistant for good)
                self.mod, self.conf = self._off
            if mod is not None or not there:
                self._off = None
            elif self.mod is not None and self.conf[0]:
                self._off = (self.mod, self.conf)
            if (mod, conf) == (self.mod, self.conf):
                return
            if self.conf[0] and (conf[0] != self.conf[0] if mod is not None
                                 else not there):
                await self._tidy(True)
            if self.client is not None:
                self.client.drop()      # (the broker says "offline")
                self.client = None
            self.mod, self.conf = mod, conf
            self.trouble, self.fails = None, 0
            self._sent, self._events = {}, collections.deque(maxlen=200)
            for w in list(self.watches):
                w.linked()
        self.poke()

    async def leave(self) -> None:
        """Another broker is about to be used: off this one, with the
        login that it was entered for."""
        async with self._guard():
            if self.conf[0]:
                await self._tidy(True)
                if self.client is not None:
                    self.client.drop()
                self.client, self.conf = None, ("", "", "", "")

    async def _tidy(self, everything: bool) -> None:
        """Take printers away from the broker: the ones removed here, or
        all of them. What can't be done now is done at the next connection
        to it."""
        kept = await lowprio.run(self._kept)
        nodes = list(dict.fromkeys(
            kept["gone"] + (kept["there"] if everything else [])))
        if not nodes and not everything or self.mod is None:
            return
        client, own = self.client, False
        if not self.connected:
            if not self.on:
                return
            client, own = self._client(kept["id"]), True
            try:
                await client.open(TIDY_TIMEOUT)
            except self.mod.Trouble as e:
                logging.warning("[pushraker] Home Assistant: %d printer(s) "
                                "not removed there: %s", len(nodes),
                                i18n.in_english(e))
                return
        for n in nodes:
            for what, topic in self.mod.topics(n).items():
                if what != "event":         # (never kept there)
                    client.publish(topic, "")
                self._sent.pop(topic, None)
        if everything:
            client.publish(self.mod.status_topic(kept["id"]), "")
        done = await client.flush(TIDY_TIMEOUT)
        if own or everything:
            # (said goodbye: else the broker leaves an "offline" behind)
            await client.close()
        if not done:
            return
        if everything:
            def forget() -> None:
                try:
                    os.remove(self._file())
                except OSError:
                    pass
            await lowprio.run(forget)
        else:
            kept["there"] = [n for n in kept["there"] if n not in nodes]
            kept["gone"] = []
            await lowprio.run(self._keep, kept)

    async def gone(self, pid: str) -> None:
        """A printer removed from Pushraker: from Home Assistant too."""
        try:
            async with self._guard():
                kept = await lowprio.run(self._kept)
                n = self.node(kept["id"], pid)
                if n not in kept["there"]:
                    return
                kept["gone"] = list(dict.fromkeys(kept["gone"] + [n]))
                await lowprio.run(self._keep, kept)
                await self._tidy(False)
        except Exception as e:
            logging.warning("[pushraker] Home Assistant: %s",
                            i18n.in_english(e))

    # -- the connection --

    def _client(self, install: str) -> Any:
        server, user, password, cert = self.conf
        return self.mod.Client(server, user, password, cert,
                               self.mod.status_topic(install), self._acked)

    async def _run(self) -> None:
        wake = self._wake
        assert wake is not None
        await self.refresh()
        while True:
            wait: Optional[float] = None
            try:
                if self.on and not self.connected:
                    await self.connect()
                if self.connected:
                    await self._look()
                    wait = LOOK
                elif self.on:
                    wait = REFUSED if self.trouble is not None and \
                        self.trouble.kind in ("login", "cert", "address") \
                        else min(AWAY[1], AWAY[0] * 2. ** min(
                            self.fails - 1, 8))
            except Exception as e:
                logging.warning("[pushraker] Home Assistant: %s",
                                i18n.in_english(e) or type(e).__name__)
                wait = AWAY[1]
            await self._sleep(wake, wait)

    async def _sleep(self, wake: asyncio.Event, wait: Optional[float]
                     ) -> None:
        """Until something happened, the connection ended or the time is
        up."""
        tasks = [asyncio.ensure_future(wake.wait())]
        if self.connected:
            tasks.append(asyncio.ensure_future(self.client.over.wait()))
        try:
            await asyncio.wait(tasks, timeout=wait,
                               return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in tasks:
                t.cancel()
        wake.clear()

    async def connect(self) -> bool:
        """A connection with the settings as they are."""
        async with self._guard():
            if self.connected or not self.on:
                return self.connected
            kept = await lowprio.run(self._kept)
            await lowprio.run(self._keep, kept)
            mod, client = self.mod, self._client(kept["id"])
            try:
                await client.open(CONNECT_TIMEOUT)
            except mod.Trouble as e:
                if self.trouble is None or self.trouble.kind != e.kind:
                    logging.info("[pushraker] Home Assistant: %s",
                                 i18n.in_english(e))
                self.trouble = e
                self.fails += 1
                return False
            except BaseException:
                client.drop()
                raise
            if self.trouble is not None:
                logging.info("[pushraker] Home Assistant: connected again")
            self.client, self.trouble, self.fails = client, None, 0
            # (the broker may have lost all of it: everything again)
            self._sent = {}
            client.publish(mod.status_topic(kept["id"]), "online")
            if kept["gone"]:
                await self._tidy(False)
            for w in self.watches:
                w.due = 0.
            self._flush_events()
            return True

    # -- sending --

    def _put(self, topic: str, payload: str) -> None:
        if self._sent.get(topic) != payload and self.connected and \
                self.client.publish(topic, payload):
            self._sent[topic] = payload

    async def _look(self) -> None:
        self._flush_events()
        due = [w for w in list(self.watches) if w.is_due()]
        if not due:
            return
        kept = await lowprio.run(self._kept)
        new = []
        for w in due:
            try:
                node = self.node(kept["id"], w.key())
                what, state = w.context.run(w.describe, self.mod, node,
                                            kept["id"])
                w.failed = False
            except Exception:
                if not w.failed:        # (said once, not every 30 s)
                    logging.exception("[pushraker] Home Assistant: %s",
                                      w.name())
                w.failed, w.due = True, time.monotonic() + EVERY
                continue
            if node not in kept["there"]:
                new.append(node)
                kept["there"].append(node)
                # (kept first: it can always be taken away again)
                await lowprio.run(self._keep, kept)
            if w not in self.watches or not self.connected:
                continue        # (removed while that was written)
            at = self.mod.topics(node)
            w.at = at
            self._put(at["config"], json.dumps(what, ensure_ascii=False))
            self._put(at["state"], json.dumps(state, ensure_ascii=False))
            if w.shot is not None:
                self.client.publish(at["picture"], w.shot)
                w.shot = None

    def tell(self, w: "Watch", payload: Dict[str, Any]) -> None:
        """A notification, now."""
        self._events.append([time.monotonic(), w, json.dumps(
            payload, ensure_ascii=False), None, 0])
        self._flush_events()

    def _flush_events(self) -> None:
        """Every one that the broker hasn't said it has, on this
        connection; not one that is late, and none before its printer is
        known to Home Assistant."""
        now = time.monotonic()
        while self._events and now - self._events[0][0] > LATE:
            self._events.popleft()
        if not self.connected:
            return
        for e in self._events:
            if e[3] is self.client or not e[1].at:
                continue
            if self._sent.get(e[1].at["config"]) is None:
                continue
            number = self.client.publish(e[1].at["event"], e[2], False, True)
            if number:
                e[3], e[4] = self.client, number

    def _acked(self, number: int) -> None:
        for e in list(self._events):
            if e[4] == number and e[3] is self.client:
                self._events.remove(e)

    # -- the plugin's Settings --

    def status(self) -> Dict[str, Any]:
        server, user, password, _cert = self.conf
        if not server:
            return {"ok": None, "text": ""}
        if user and not password:
            return {"ok": False, "text": i18n.t("srv.hass.no_password")}
        if self.connected:
            return {"ok": True, "text": i18n.t("srv.hass.connected")}
        if self.trouble is not None:
            return {"ok": False, "text": str(self.trouble)}
        return {"ok": None, "text": ""}

    def describe(self, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """The plugin list with how the connection stands."""
        for x in rows:
            if x.get("id") == ID and x.get("installed") and \
                    x.get("enabled") is not False:
                x["status"] = self.status()
        return rows


async def connect(args: Dict[str, Any]) -> Dict[str, Any]:
    """Connect (and Reconnect): what is typed tried at once, and kept when
    it works. {"ok", "text", "cert": a certificate to trust first}."""
    reg, mod = extensions.REGISTRY, await lowprio.run(plugin)
    if mod is None:
        return {"ok": False, "text": i18n.t("srv.hass.off")}
    try:
        server = mod.origin(args.get("server"))
        user = mod.clean_option("user", args.get("user"))
        password = mod.clean_option("password", args.get("token"))
    except mod.Trouble as e:
        return {"ok": False, "text": str(e)}
    old = await lowprio.run(reg.options, ID)
    same = server == old.get("server")
    if user and not password:
        # The one that is stored: only for the broker and the user it was
        # entered for
        if same and user == old.get("user"):
            password = await lowprio.run(reg.secret, ID, "password")
        if not password:
            return {"ok": False, "text": i18n.t("srv.hass.type_password")}
    cert = str(args.get("trust") or "") or (
        str(old.get("certificate") or "") if same else "")
    if not mod.RX_CERT.fullmatch(cert):
        cert = ""
    client = mod.Client(server, user, password, cert)
    try:
        await client.open(CONNECT_TIMEOUT)
    except mod.Trouble as e:
        return {"ok": False, "text": str(e), "cert": e.cert}
    await client.close()

    def store() -> None:
        # (the address first: another one drops the password of the last)
        for k, v in (("server", server), ("user", user),
                     ("password", password),
                     ("certificate", cert if client.tls else "")):
            reg.set_option(ID, k, v)
    if not same:
        # (the old broker is tidied up with its own login)
        await LINK.leave()
    await lowprio.run(store)
    await LINK.refresh()
    await LINK.connect()
    LINK.poke()
    return LINK.status()


LINK = Link()


class Watch:
    """One printer here (c: its component)."""

    def __init__(self, c: Any) -> None:
        self.c = c
        self.context = contextvars.copy_context()
        self.due = 0.
        self.at: Dict[str, str] = {}
        self.shot: Optional[bytes] = None       # a picture not sent yet
        self.failed = False
        self._was: Any = None
        self._clocks: Dict[str, float] = {}

    # Its name as the page has it (standalone; else the component's)
    shown: Optional[Callable[[], str]] = None

    def key(self) -> str:
        return str(getattr(self.c, "printer_key", "") or "printer")

    def name(self) -> str:
        if self.shown is not None:
            return str(self.shown())
        return str((getattr(self.c, "settings", None) or {}).get("name")
                   or self.c.name)

    def linked(self) -> None:
        self.at, self.shot, self.due = {}, None, 0.

    # -- notifications --

    def told(self, rid: str, key: str, title: str, text: str,
             event: Optional[Dict[str, Any]] = None) -> None:
        """A notification goes out. Never raises, never waits."""
        try:
            if not LINK.on:
                return
            ev = event or {}
            out: Dict[str, Any] = {
                "event_type": kind_of(rid),
                "notification": self.c._hist_label(rid, key),
                "title": str(title)[:MESSAGE_MAX],
                "message": str(text)[:MESSAGE_MAX]}
            file = ev.get("file") or (
                self.values().get("file") if self.c._busy() else None)
            if file:
                out["file"] = str(file)
            if ev.get("reason"):
                out["reason"] = str(ev["reason"])[:TEXT_MAX]
            fault = ev.get("fault")
            if isinstance(fault, dict) and fault.get("code"):
                out["code"] = str(fault["code"])
            repeat = ev.get("repeat")
            if isinstance(repeat, dict) and repeat.get("number"):
                out["repeat"] = int(repeat["number"])
            LINK.tell(self, out)
            LINK.poke()         # (what it is about shows in the values)
        except Exception:
            logging.exception("[pushraker] Home Assistant: %s", rid)

    async def picture(self, path: Optional[str]) -> None:
        """A notification's camera picture, before its file goes."""
        if not LINK.on or not path:
            return

        def read() -> Optional[bytes]:
            if os.path.getsize(path) > PICTURE_MAX:
                return None
            with open(path, "rb") as f:
                data = f.read(PICTURE_MAX)
            return data if data[:3] == b"\xff\xd8\xff" else None
        try:
            data = await lowprio.run(read)
        except Exception as e:
            logging.info("[pushraker] Home Assistant's picture: %s", e)
            return
        if data:
            self.shot, self.due = data, 0.
            LINK.poke()

    # -- values --

    def is_due(self) -> bool:
        """Something changed (cheap to see), or it is time to look at what
        moves by itself."""
        now = time.monotonic()
        c = self.c
        try:
            quick: Any = (c._ps_state(), c._maint_reached(),
                          c.waits_for(), i18n.language(),
                          tuple(sorted(c.short_now)))
        except Exception:
            quick = None
        if quick == self._was and now < self.due:
            return False
        self._was, self.due = quick, now + EVERY
        return True

    def _clock(self, key: str, left: Any) -> Optional[str]:
        """The moment `left` seconds from now, as Home Assistant reads it;
        the one before when it hardly moved."""
        if left is None:
            self._clocks.pop(key, None)
            return None
        at = time.time() + max(0., float(left))
        was = self._clocks.get(key)
        if was is None or abs(at - was) >= CLOCK_STEP:
            was = self._clocks[key] = at
        return datetime.datetime.fromtimestamp(
            was, datetime.timezone.utc).isoformat(timespec="seconds")

    def values(self) -> Dict[str, Any]:
        """A print's own, empty outside of one."""
        c = self.c
        read = c._job_values()

        def v(*path: str) -> Any:
            try:
                return read(path)
            except Exception:
                return None
        return {"progress": v("progress"), "layer": v("layer"),
                "layers": v("layers"), "file": v("file"),
                "left": v("time", "remaining"), "prep": v("time", "prep"),
                "pause": v("pauses", "next", "left")}

    def describe(self, mod: Any, node: str, install: str
                 ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """(the device, its values) as they are now."""
        c = self.c
        reached = c._maint_reached()
        ps = c._ps_state()
        status: Optional[str] = "offline" if not reached else {
            "standby": "idle"}.get(ps, ps) or None
        reason = " ".join(c.waits_for().split())
        klipper = compat.klippy_state(c.server) if reached else ""
        if klipper in ("shutdown", "error"):
            status = "error"
        elif klipper == "disconnected":
            status = "offline"
        if status not in mod.STATES:
            status = None
        got = self.values() if c._busy() and reached else {}
        left = got.get("left")
        done = got.get("progress")
        maint = [str(i.get("name")) for i in c._maint_items()
                 if c._maint.due(i)]
        state = {
            "status": status,
            "attention": "ON" if reason else "OFF",
            "reason": reason[:TEXT_MAX] or None,
            "progress": int(done) if isinstance(done, (int, float))
            else None,
            "eta": self._clock("eta", None if left is None else float(left)
                               + float(got.get("prep") or 0.)),
            "next_pause": self._clock("next_pause", got.get("pause")),
            "layer": got.get("layer"), "layers": got.get("layers"),
            "file": str(got["file"])[:TEXT_MAX] if got.get("file") else None,
            "filament_short": "ON" if c.short_now and c._busy() else "OFF",
            "maintenance": "ON" if maint else "OFF",
            "maintenance_jobs": maint}
        try:
            model = str(c.printer.model(getattr(c, "_hostname", "")) or "")
            if model == "generic":      # (not known yet)
                model = ""
        except Exception:
            model = ""
        try:
            page = str(c.page_url() or "")
        except Exception:
            page = ""
        return mod.discovery(node, install, self.name(), model, __version__,
                             page, kinds()), state
