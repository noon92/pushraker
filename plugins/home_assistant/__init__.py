# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Home Assistant (https://www.home-assistant.io), through the MQTT broker
it uses: each printer as a device with its entities, by Home Assistant's
MQTT discovery (https://www.home-assistant.io/integrations/mqtt/, device
discovery: Home Assistant 2024.11 or later).

This file has the two formats: a small MQTT 3.1.1 client that only ever
publishes (it subscribes to nothing, so nothing on the broker can control
Pushraker or a printer), and the discovery message. Pushraker
(pushraker.hass) decides what is sent, and when.

Topics hold random-looking ids, never a name or an address:

  homeassistant/device/pushraker_<printer>/config   what the device is
  pushraker/<install>/status                        online or offline
  pushraker/<printer>/state                         its values (JSON)
  pushraker/<printer>/picture                       the newest camera picture
  pushraker/<printer>/event                         a notification (JSON)

All but the event are retained (Home Assistant has them again after it
restarts); an empty retained message takes one away."""

from __future__ import annotations

import asyncio
import hashlib
import re
import socket
import ssl
import struct
import urllib.parse
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    from pushraker.i18n import extension
    T = extension("home_assistant")
except ImportError:
    # A Pushraker from before languages: in English
    def T(_key: str, _english: str, _many: str = "", **values: Any) -> str:
        return re.sub(r"\{(\w+)\}", lambda m: str(values.get(
            m.group(1), m.group(0))),
            _many if _many and str(values.get("n")) != "1" else _english)

PREFIX = "homeassistant"
BASE = "pushraker"
PORTS = {"mqtt": 1883, "mqtts": 8883}
KEEPALIVE = 60
# Written and not taken by the broker: more than this and the connection is
# given up (a broker that stopped reading), not memory filled
MAX_WAITING = 8 * 1024 * 1024
MAX_PACKET = 256 * 1024         # from the broker: only short answers
# The broker only ever answers (a ping, a message it was to confirm): more
# packets than that from it, and the connection is given up (a flood of
# them kept Pushraker, and on a printer Moonraker, from anything else)
UNASKED = 20
RX_HOST = re.compile(r"[A-Za-z0-9._:-]{1,253}")
RX_CERT = re.compile(r"[0-9a-f]{64}")


class Trouble(Exception):
    """No connection. kind: "address", "login", "cert" (cert: the
    certificate the broker showed, to be trusted by the user), "away",
    "answer"."""

    def __init__(self, kind: str, text: str, cert: str = "") -> None:
        super().__init__(text)
        self.kind = kind
        self.cert = cert


# ---- the settings ---------------------------------------------------------

def origin(address: Any) -> str:
    """The broker of an address as it was typed or pasted, as it is
    stored: mqtt://192.168.1.30:1883. Home Assistant's own page
    (http://homeassistant.local:8123) stands for the broker beside it."""
    text = str(address or "").strip()
    if text and "://" not in text:
        text = "mqtt://" + text
    try:
        at = urllib.parse.urlsplit(text)
        host, port = at.hostname or "", at.port
        scheme = {"mqtt": "mqtt", "tcp": "mqtt", "mqtts": "mqtts",
                  "ssl": "mqtts"}.get(at.scheme, "")
        if at.scheme in ("http", "https"):
            scheme, port = "mqtt", None if port in (None, 8123) else port
    except ValueError:
        host, port, scheme, at = "", None, "", None
    if at is None or not scheme or at.username or at.password or \
            not RX_HOST.fullmatch(host) or port == 0:
        raise Trouble("address", T(
            "home_assistant.error.address",
            "{address} isn't a broker's address. For example:"
            " 192.168.1.30", address=str(address)[:100]))
    if port == 8883:
        scheme = "mqtts"
    return f"{scheme}://{_netloc(host)}:{port or PORTS[scheme]}"


def _netloc(host: str) -> str:
    return f"[{host}]" if ":" in host else host


def clean_option(key: str, value: Any) -> str:
    """One of its settings as it is stored (extensions.set_option)."""
    text = str(value or "")
    if key == "server":
        return origin(text) if text.strip() else ""
    if len(text.encode("utf-8")) > 1000 or \
            any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise Trouble("login", T(
            "home_assistant.error.login_form",
            "A user name or password can't have that in it."))
    return text.strip() if key == "user" else text


# ---- MQTT -----------------------------------------------------------------

def _text(s: str) -> bytes:
    b = s.encode("utf-8")
    return struct.pack("!H", len(b)) + b


def _packet(head: int, body: bytes) -> bytes:
    n, size = len(body), b""
    while True:
        n, low = n >> 7, n & 127
        size += bytes([low | (128 if n else 0)])
        if not n:
            return bytes([head]) + size + body


class Client:
    """One connection. open(), then publish() as often as needed; `over` is
    set when it ends. on_ack(number): the broker has that message."""

    def __init__(self, server: str, user: str = "", password: str = "",
                 cert: str = "", will: str = "",
                 on_ack: Optional[Callable[[int], None]] = None) -> None:
        at = urllib.parse.urlsplit(server)
        self.host, self.port = at.hostname or "", at.port or 1883
        self.tls = at.scheme == "mqtts"
        self.user, self.password, self.cert = user, password, cert
        self.will = will
        self.on_ack = on_ack
        self.over = asyncio.Event()
        self._r: Any = None
        self._w: Any = None
        self._tasks: List["asyncio.Task[None]"] = []
        self._number = 0
        self._pongs: List["asyncio.Future[bool]"] = []
        self._heard = 0.
        self._owed = 0          # answers the broker has yet to give

    @property
    def name(self) -> str:
        return f"{_netloc(self.host)}:{self.port}"

    async def open(self, timeout: float = 10.) -> None:
        try:
            await asyncio.wait_for(self._open(), timeout)
        except asyncio.TimeoutError:
            self.drop()
            raise Trouble("away", T(
                "home_assistant.error.silent",
                "{server} doesn't answer.", server=self.name)) from None
        except Trouble:
            self.drop()
            raise
        except socket.gaierror:
            self.drop()
            raise Trouble("away", T(
                "home_assistant.error.name",
                "No computer named {host} was found.",
                host=self.host)) from None
        except ssl.SSLError:
            self.drop()
            raise Trouble("answer", T(
                "home_assistant.error.no_tls",
                "{server} answers, but not with an encrypted connection.",
                server=self.name)) from None
        except (asyncio.IncompleteReadError, ConnectionResetError):
            self.drop()
            raise self._odd() from None
        except OSError:
            self.drop()
            raise Trouble("away", T(
                "home_assistant.error.away",
                "Couldn't reach {server}.", server=self.name)) from None

    def _odd(self) -> Trouble:
        return Trouble("answer", T(
            "home_assistant.error.answer",
            "{server} answers, but not as an MQTT broker does.",
            server=self.name))

    async def _open(self) -> None:
        loop = asyncio.get_running_loop()
        if self.tls:
            await self._open_tls(loop)
        else:
            self._r, self._w = await asyncio.open_connection(
                self.host, self.port, limit=MAX_PACKET)
        # (what goes out now goes: a state isn't held back for more)
        sock = self._w.get_extra_info("socket")
        if sock is not None:
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
        flags, body = 2, b""            # (a clean session)
        if self.will:
            flags |= 4 | 32
            body += _text(self.will) + _text("offline")
        if self.user or self.password:
            flags |= 128
            body += _text(self.user)
            if self.password:
                flags |= 64
                body += _text(self.password)
        client = "pushraker-" + hashlib.sha256(
            self.will.encode()).hexdigest()[:12] if self.will else ""
        self._w.write(_packet(0x10, _text("MQTT") + bytes([4, flags])
                              + struct.pack("!H", KEEPALIVE) + _text(client)
                              + body))
        kind, said = await self._read()
        if kind != 2 or len(said) != 2:
            raise self._odd()
        if said[1] in (4, 5):
            raise Trouble("login", T(
                "home_assistant.error.login",
                "{server} doesn't accept this user name and password.",
                server=self.name) if self.user or self.password else T(
                "home_assistant.error.no_login",
                "{server} wants a user name and password.",
                server=self.name))
        if said[1]:
            raise self._odd()
        self._heard = loop.time()
        self._tasks = [loop.create_task(self._listen()),
                       loop.create_task(self._alive())]

    async def _open_tls(self, loop: Any) -> None:
        def strict() -> ssl.SSLContext:
            return ssl.create_default_context()

        def any_() -> ssl.SSLContext:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            return ctx

        async def go(ctx: ssl.SSLContext) -> str:
            self._r, self._w = await asyncio.open_connection(
                self.host, self.port, ssl=ctx, limit=MAX_PACKET,
                server_hostname=self.host)
            der = self._w.get_extra_info("ssl_object").getpeercert(True)
            return hashlib.sha256(der or b"").hexdigest()
        if not self.cert:
            try:
                # (reading the computer's certificates takes a while)
                await go(await loop.run_in_executor(None, strict))
                return
            except ssl.SSLCertVerificationError:
                pass
        # Not one that the computer trusts by itself (most brokers at home
        # sign their own): only the very certificate that the user trusted.
        # Nothing was sent yet, the password least of all
        shown = await go(any_())
        if shown == self.cert:
            return
        raise Trouble("cert", T(
            "home_assistant.error.cert_changed",
            "{server} shows another certificate than the one you trusted.",
            server=self.name) if self.cert else T(
            "home_assistant.error.cert",
            "{server} has a certificate that this computer can't confirm.",
            server=self.name), shown)

    async def _read(self) -> Tuple[int, bytes]:
        head = (await self._r.readexactly(1))[0]
        size = shift = 0
        while True:
            b = (await self._r.readexactly(1))[0]
            size |= (b & 127) << shift
            shift += 7
            if not b & 128:
                break
            if shift > 21:
                raise self._odd()
        if size > MAX_PACKET:
            raise self._odd()
        return head >> 4, await self._r.readexactly(size) if size else b""

    async def _listen(self) -> None:
        loop = asyncio.get_running_loop()
        try:
            while True:
                kind, body = await self._read()
                self._heard = loop.time()
                self._owed -= 1
                if self._owed < -UNASKED:
                    return
                if kind == 4 and len(body) >= 2 and self.on_ack:
                    self.on_ack(struct.unpack("!H", body[:2])[0])
                elif kind == 13 and self._pongs:
                    f = self._pongs.pop(0)
                    if not f.done():
                        f.set_result(True)
        except (OSError, EOFError, Trouble):
            pass
        finally:
            self.drop()

    async def _alive(self) -> None:
        loop = asyncio.get_running_loop()
        while not self.over.is_set():
            await asyncio.sleep(KEEPALIVE / 2.)
            if loop.time() - self._heard > KEEPALIVE * 1.5:
                self.drop()             # (a cable pulled: nobody says so)
                return
            self._ping()

    def _ping(self) -> "asyncio.Future[bool]":
        f: "asyncio.Future[bool]" = asyncio.get_running_loop().create_future()
        self._pongs.append(f)
        if self._write(_packet(0xC0, b"")):
            self._owed += 1
        elif not f.done():
            f.set_result(False)
        return f

    def _write(self, data: bytes) -> bool:
        if self.over.is_set() or self._w is None:
            return False
        if self._w.transport.get_write_buffer_size() > MAX_WAITING:
            self.drop()
            return False
        self._w.write(data)
        return True

    def publish(self, topic: str, payload: Any, retain: bool = True,
                sure: bool = False) -> int:
        """One message, sent at once. sure: the broker says that it has it
        (on_ack, by the number given back). 0: not sent."""
        body = payload.encode("utf-8") if isinstance(payload, str) \
            else bytes(payload)
        number = 1
        if sure:
            number = self._number = self._number % 65535 + 1
            body = struct.pack("!H", number) + body
        if not self._write(_packet(
                0x30 | (2 if sure else 0) | (1 if retain else 0),
                _text(topic) + body)):
            return 0
        self._owed += 1 if sure else 0
        return number

    async def flush(self, timeout: float = 5.) -> bool:
        """Whether the broker has everything that was sent (it answers in
        order)."""
        if self.over.is_set():
            return False
        try:
            return await asyncio.wait_for(self._ping(), timeout)
        except asyncio.TimeoutError:
            return False

    def drop(self) -> None:
        """Cut off, as when the power goes: the broker then says
        "offline" for us."""
        self._end(True)

    def _end(self, abort: bool) -> None:
        if self.over.is_set():
            return
        self.over.set()
        for f in self._pongs:
            if not f.done():
                f.set_result(False)
        self._pongs = []
        if self._w is not None:
            try:
                self._w.transport.abort() if abort else self._w.close()
            except Exception:
                pass
        try:
            me: Any = asyncio.current_task()
        except RuntimeError:
            me = None
        for t in self._tasks:
            if t is not me:
                t.cancel()

    async def close(self) -> None:
        """Goodbye said: nothing more from the broker in our name."""
        if self._write(_packet(0xE0, b"")):
            try:
                await asyncio.wait_for(self._w.drain(), 2.)
            except (asyncio.TimeoutError, OSError):
                pass
        self._end(False)


# ---- what Home Assistant is told ------------------------------------------

def topics(node: str) -> Dict[str, str]:
    """A printer's topics, by what they hold."""
    return {"config": f"{PREFIX}/device/{BASE}_{node}/config",
            "state": f"{BASE}/{node}/state",
            "picture": f"{BASE}/{node}/picture",
            "event": f"{BASE}/{node}/event"}


def status_topic(install: str) -> str:
    return f"{BASE}/{install}/status"


STATES = ("idle", "printing", "paused", "complete", "cancelled", "error",
          "offline")


def discovery(node: str, install: str, name: str, model: str,
              version: str, page: str, events: List[str]) -> Dict[str, Any]:
    """The printer as a Home Assistant device. events: the kinds of
    notification it can have."""
    at = topics(node)

    def entity(platform: str, key: str, label: str, icon: str = "",
               **more: Any) -> Dict[str, Any]:
        out = {"platform": platform, "unique_id": f"{BASE}_{node}_{key}",
               "name": label}
        if icon:
            out["icon"] = "mdi:" + icon
        if platform in ("sensor", "binary_sensor"):
            out.update(state_topic=at["state"],
                       value_template="{{ value_json.%s }}" % key)
        out.update(more)
        return out

    def yes(key: str, label: str, says: str = "", of: str = "",
            **more: Any) -> Dict[str, Any]:
        """On or off; `says`: its attribute, from the value `of`."""
        if says:
            more.update(
                json_attributes_topic=at["state"],
                json_attributes_template="{{ {'%s': value_json.%s} | tojson }}"
                % (says, of))
        return entity("binary_sensor", key, label, **more)
    cmps = {
        "status": entity(
            "sensor", "status", T("home_assistant.entity.status", "Status"),
            "printer-3d", device_class="enum", options=list(STATES)),
        "attention": yes(
            "attention", T("home_assistant.entity.attention",
                           "Needs attention"), "reason", "reason",
            device_class="problem"),
        "reason": entity(
            "sensor", "reason", T("home_assistant.entity.reason",
                                  "Attention reason"),
            "alert-circle-outline"),
        "progress": entity(
            "sensor", "progress", T("home_assistant.entity.progress",
                                    "Progress"),
            "progress-clock", unit_of_measurement="%"),
        "eta": entity(
            "sensor", "eta", T("home_assistant.entity.eta", "ETA"),
            "clock-end", device_class="timestamp"),
        "next_pause": entity(
            "sensor", "next_pause", T("home_assistant.entity.next_pause",
                                      "Next planned pause"),
            "pause-circle-outline", device_class="timestamp"),
        "layer": entity(
            "sensor", "layer", T("home_assistant.entity.layer", "Layer"),
            "layers"),
        "layers": entity(
            "sensor", "layers", T("home_assistant.entity.layers",
                                  "Total layers"), "layers-triple"),
        "file": entity(
            "sensor", "file", T("home_assistant.entity.file", "File"),
            "file-outline"),
        "filament_short": yes(
            "filament_short", T("home_assistant.entity.filament_short",
                                "Not enough filament"),
            device_class="problem"),
        "maintenance": yes(
            "maintenance", T("home_assistant.entity.maintenance",
                             "Maintenance due"), "jobs", "maintenance_jobs",
            device_class="problem"),
        "notification": entity(
            "event", "notification", T("home_assistant.entity.notification",
                                       "Notification"),
            "bell", state_topic=at["event"], event_types=events),
        "picture": entity(
            "image", "picture", T("home_assistant.entity.picture",
                                  "Picture"),
            image_topic=at["picture"], content_type="image/jpeg"),
    }
    # (no version: Home Assistant would call Pushraker's the firmware)
    device = {"identifiers": [f"{BASE}_{node}"], "name": name}
    if model:
        device["model"] = model
    if re.match(r"https?://", page):
        device["configuration_url"] = page
    return {"device": device,
            "origin": {"name": "Pushraker", "sw_version": version,
                       "support_url": "https://github.com/noon92/pushraker"},
            "availability_topic": status_topic(install),
            "components": cmps}
