# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The MQTT destination: each notification as one message on a broker (the
program that passes MQTT messages on), and its picture as another.

A small MQTT 3.1.1 client, only what a send needs: connect, publish, wait
until the broker says that it has it, goodbye. It never subscribes, so
nothing on a broker can control Pushraker or a printer.

  <topic>            the notification (JSON, component._mqtt_text)
  <topic>/picture    its picture (the file as it is), sent before it

Neither is retained: a program that connects later isn't told an old
notification as if it were new."""

from __future__ import annotations

import contextlib
import re
import socket
import ssl
import struct
import time
import uuid
from typing import Any, List, Optional, Tuple
from urllib.parse import urlsplit

from . import addresses, arrived, within

PORTS = {"mqtt": 1883, "mqtts": 8883}
SCHEMES = {"mqtt": "mqtt", "tcp": "mqtt", "mqtts": "mqtts", "ssl": "mqtts"}
CONNECT_TIMEOUT = 10.
ANSWER_TIMEOUT = 20.
MAX_ANSWER = 1024           # a broker's answers are a few bytes
MAX_ANSWERS = 50
PICTURE_MAX = 8 * 1024 * 1024
TOPIC_MAX = 200             # bytes: a letter of another script is 2 to 4


class Refused(Exception):
    """why: "login" (user name or password), "odd" (not a broker's
    answer), "busy" (the broker isn't available now)."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


def address(text: Any) -> str:
    """A broker's address as it is stored, mqtt://192.168.1.30:1883, of
    what was typed (192.168.1.30); "" when it isn't one."""
    text = str(text or "").strip().rstrip("/")
    if text and "://" not in text:
        text = "mqtt://" + text
    try:
        at = urlsplit(text)
        host, port = at.hostname or "", at.port
    except ValueError:
        return ""
    scheme = SCHEMES.get(at.scheme, "")
    if not scheme or at.username or at.password or port == 0 or \
            at.path or at.query:
        return ""
    host = addresses.host(host)
    if not host:
        return ""
    if port == 8883:
        scheme = "mqtts"
    host = f"[{host}]" if ":" in host else host
    return f"{scheme}://{host}:{port or PORTS[scheme]}"


def topic_ok(text: str) -> bool:
    """A topic that can be published to: no wildcards, not the broker's
    own ($SYS). (A / at its start or end is part of it: another topic.)"""
    return 0 < len(text.encode("utf-8")) <= TOPIC_MAX and not (
        re.search(r"[+#\x00-\x1f\x7f]", text) or text[0] == "$")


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


def _exactly(sock: Any, n: int, until: float) -> bytes:
    out = b""
    while len(out) < n:
        left = until - time.monotonic()
        if left <= 0:
            raise socket.timeout("timed out")
        sock.settimeout(left)
        got = sock.recv(n - len(out))
        if not got:
            raise ConnectionResetError("closed by the broker")
        out += got
    return out


def _read(sock: Any, until: float) -> Tuple[int, bytes]:
    head = _exactly(sock, 1, until)[0]
    size = shift = 0
    while True:
        b = _exactly(sock, 1, until)[0]
        size |= (b & 127) << shift
        shift += 7
        if not b & 128:
            break
        if shift > 21:
            raise Refused("odd")
    if size > MAX_ANSWER:
        raise Refused("odd")
    return head >> 4, _exactly(sock, size, until)


def _connect(sock: Any, user: str, password: str) -> None:
    flags, more = 2, b""            # (a clean session)
    if user:
        flags |= 128
        more += _text(user)
        if password:
            flags |= 64
            more += _text(password)
    # (its own name each time: a broker closes the first of two
    # connections that have the same)
    name = "pushraker-" + uuid.uuid4().hex[:12]
    sock.sendall(_packet(0x10, _text("MQTT") + bytes([4, flags])
                         + struct.pack("!H", 60) + _text(name) + more))
    kind, said = _read(sock, time.monotonic() + ANSWER_TIMEOUT)
    if kind != 2 or len(said) != 2:
        raise Refused("odd")
    if said[1]:
        raise Refused({3: "busy", 4: "login", 5: "login"}.get(
            said[1], "odd"))


def send(server: str, user: str, password: str,
         messages: List[Tuple[str, bytes]], verify: bool = True) -> None:
    """All of them, in order; returns when the broker has each. Raises
    Refused, or an OSError."""
    at = urlsplit(server)
    host = at.hostname or ""
    sock: Any = within.connection(
        (host, at.port or PORTS.get(at.scheme, 1883)), CONNECT_TIMEOUT)
    try:
        if at.scheme == "mqtts":
            sock.settimeout(CONNECT_TIMEOUT)
            context = ssl.create_default_context()
            if not verify:
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
            sock = context.wrap_socket(
                sock, server_hostname=host)
        try:
            _connect(sock, user, password)
        except ConnectionResetError:
            # (something else at that port: it hangs up at once)
            raise Refused("odd") from None
        waiting = set()
        for n, (topic, payload) in enumerate(messages, 1):
            sock.settimeout(ANSWER_TIMEOUT * 3)
            sock.sendall(_packet(0x32, _text(topic) + struct.pack("!H", n)
                                 + payload))
            waiting.add(n)
        until = time.monotonic() + ANSWER_TIMEOUT
        try:
            for _ in range(MAX_ANSWERS):
                if not waiting:
                    break
                kind, said = _read(sock, until)
                if kind == 4 and len(said) >= 2:
                    waiting.discard(struct.unpack("!H", said[:2])[0])
            if waiting:
                raise Refused("odd")
        except (OSError, Refused):
            arrived.no_answer()
            raise
        # (the broker has it all: gone before the goodbye, it still has)
        with contextlib.suppress(OSError):
            sock.sendall(_packet(0xE0, b""))
    finally:
        try:
            sock.close()
        except OSError:
            pass


def picture(path: Optional[str]) -> Optional[bytes]:
    """A picture's bytes; None: none, or too large to send."""
    try:
        with open(path or "", "rb") as f:
            data = f.read(PICTURE_MAX + 1)
    except OSError:
        return None
    return data if 0 < len(data) <= PICTURE_MAX else None
