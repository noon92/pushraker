# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What a destination answers, never whole in memory.

A wrong address (a camera's stream, a file) can answer with hundreds of
megabytes, in Moonraker's own process on a printer. Here only the start of an
answer is read, which is all any service needs: LIMIT (MOST for what isn't
inside limited(): the settings page's own questions).

limited() is what sending.py's senders are in; read() is where web.py gets
its answers from."""

from __future__ import annotations

import email.utils
import http.client
import logging
import re
import socket
import threading
import time
import zlib
from contextlib import contextmanager
from typing import (Any, Callable, Dict, Iterator, Optional, Sequence,
                    Tuple)
from urllib.parse import urljoin

from . import within

LIMIT = 64 * 1024
MOST = 4 * 1024 * 1024
PIECE = 4096
# An answer's text, at the very most: a server that sends a byte now and
# then (an event stream's address) never runs into the read timeout, and
# would keep its sending thread for ever. Every destination shares a few
# of those threads. Its first lines have as long, from when the message is
# sent (however long that takes: a picture over a slow connection)
WITHIN = 30.
# What a server that can't take it now may say with one of these: how long
# to wait. It goes where the senders' messages go (component.SendLog), and
# wait_of() reads it there
WAIT_CODES = (408, 425, 429, 500, 502, 503, 504)
WAIT_SAID = "Retry-After: "
log = logging.getLogger("pushraker.send")   # (sending.LOG)
_here = threading.local()


# The longest that one answer holds up its destination's later messages: a
# server (or what stands before it) can say an hour
WAIT_MOST = 120.
# A web page: that of a hotspot that wants a login, or of whatever else is at
# a wrong address
_PAGE = re.compile(rb"<(?:!doctype\s+html|/?(?:html|head|body|title|meta|"
                   rb"script|style|h1|center)\b)", re.I)
_TAG = re.compile(rb"<[!/a-z]", re.I)


def is_page(answer: Any) -> bool:
    # (without the zeros of UTF-16)
    text = (answer.content or b"").replace(b"\0", b"").lstrip(
        b"\xef\xbb\xbf\xff\xfe \t\r\n")
    if "text/html" in str(answer.headers.get("Content-Type") or "").lower():
        return text[:1] not in (b"{", b"[") and bool(_TAG.search(text))
    return text[:1] == b"<" and bool(_PAGE.search(text))


def refused(answer: Any, failed: Callable[[Dict[str, Any]], Any]) -> str:
    """Why a good answer (2xx) means that the message isn't there (a reason
    of services.CAUSES); "": it is. Only a web page does, and a service that
    says itself that it failed (failed: whether its JSON does). Whatever else
    comes, an answer that is empty or that nobody knows, the message is there:
    a proxy or a compatible server can have one of its own, and it would be
    sent again and again."""
    if answer.status_code == 204:       # (it has no answer to give)
        return ""
    if is_page(answer):
        return "page"
    try:
        got = answer.json()
    except ValueError:
        return ""
    return "odd" if isinstance(got, dict) and failed(got) else ""


def say_wait(code: int, said: Any) -> None:
    """A server's Retry-After (seconds, or a date), as seconds."""
    said = str(said or "").strip()
    if code not in WAIT_CODES or not said:
        return
    if not said.isdigit():
        try:
            at = email.utils.parsedate_to_datetime(said).timestamp()
        except (TypeError, ValueError, OverflowError):
            return
        said = str(max(0, round(at - time.time())))
    log.debug("%s%s", WAIT_SAID, said[:9])


def wait_of(messages: Sequence[str]) -> float:
    """The seconds a failed send's server asked to wait, WAIT_MOST at most;
    0: it didn't."""
    return max((min(float(m.group(1)), WAIT_MOST) for m in (
        re.fullmatch(re.escape(WAIT_SAID) + r"(\d+)", x) for x in messages)
        if m), default=0.)


@contextmanager
def limited(stay: Any = False, seconds: Optional[float] = None
            ) -> Iterator[None]:
    """Requests made by this thread meanwhile: their answers cut at
    LIMIT. stay: a message sent on to another address as a GET (http
    to https) hasn't arrived there, whatever that answers; or a function
    (method, code, from where, to where) that says when. seconds: how long
    all of it may take."""
    before = getattr(_here, "on", False), getattr(_here, "stay", False)
    _here.on, _here.stay = True, stay
    try:
        with within.whole(seconds):
            yield
    finally:
        _here.on, _here.stay = before


def stays(code: int, at: str, to: str, headers: Any,
          method: str = "POST") -> bool:
    """Whether an answer that points to another address is the last one: a
    message that would go on as a GET (limited), or Gotify's token, which is
    in a header of its own, to another server or without encryption (a login
    is taken off by web.py)."""
    stay = getattr(_here, "stay", False)
    if stay and code in (301, 302, 303):
        if not callable(stay):
            return True
        if stay(method, code, at, urljoin(at, to)):
            return True
    if "X-Gotify-Key" not in headers:
        return False
    try:
        return not within.same_server(at, urljoin(at, to))
    except ValueError:
        return True


def read(line: Any, method: str, url: str) -> Any:
    """The answer to what was sent (line: web._Line): its start, for WITHIN
    at most, and before it its first lines as long; its first byte is waited
    for as long as the caller's read timeout (a server may be thinking).
    After that the send has failed.
    Not one that has said 2xx: the message is there, whatever becomes of the
    rest."""
    from . import web
    most = LIMIT if getattr(_here, "on", False) else MOST
    sock = line.sock
    raw = http.client.HTTPResponse(line, method=method)
    line.begun()
    try:
        with within.Limit(WITHIN) as limit:
            limit.on(sock)
            try:
                raw.begin()
            except (OSError, http.client.HTTPException):
                if isinstance(raw.status, int) and 200 <= raw.status < 300:
                    # (cut off among its headers)
                    answer = web.Response(raw.status, url=url)
                    answer.pushraker_part = True
                    return answer
                if not limit.late:
                    raise
                raise socket.timeout("timed out") from None
            good = 200 <= raw.status < 300
            if limit.late and not good:
                # (as a server that says nothing at all; lines cut off look
                # like all there were)
                raise socket.timeout("timed out")
            part = limit.late
        say_wait(raw.status, raw.headers.get("Retry-After"))
        got, cut = _start(sock, raw, most, good)
    finally:
        raw.close()
    answer = web.Response(raw.status, raw.headers, got[:most], url)
    size = str(raw.headers.get("Content-Length") or "")
    answer.pushraker_part = part or cut or method != "HEAD" and \
        size.isdigit() and len(got) < min(int(size), most) and \
        not raw.headers.get("Content-Encoding")
    return answer


def _start(sock: Any, raw: Any, most: int, good: bool) -> Tuple[bytes, bool]:
    """(The first bytes of an answer, whether they stopped too early.) A
    connection that ends there has said its number all the same: 413, and
    hung up."""
    got = bytearray()
    until = time.monotonic() + WITHIN
    late = False
    # (one that says nothing more never gets to the next line here)
    with within.Limit(WITHIN) as limit:
        limit.on(sock)
        try:
            for piece in _unpacked(raw):
                got += piece
                late = limit.late or time.monotonic() > until
                if late or len(got) >= most:
                    break
        except (OSError, http.client.HTTPException, zlib.error):
            if good or not limit.late:
                return bytes(got), True
        late = late or limit.late
    if late and not good:
        raise ConnectionError(f"no whole answer within {WITHIN:.0f} seconds")
    return bytes(got), late


def _pieces(raw: Any) -> Iterator[bytes]:
    """The answer as it comes in: each piece what one read of the
    connection brought, so that a slow answer is seen to be slow."""
    while True:
        piece = raw.read1(PIECE)
        if not piece:
            return
        yield piece


def _unpacked(raw: Any) -> Iterator[bytes]:
    """One that came packed although it was asked not to: a little at a time,
    as a small one can unpack into a huge one."""
    if str(raw.headers.get("Content-Encoding") or "").strip().lower() not in (
            "gzip", "x-gzip", "deflate"):
        yield from _pieces(raw)
        return
    z = zlib.decompressobj(47)      # (gzip or deflate, by its first bytes)
    for piece in _pieces(raw):
        while piece:
            yield z.decompress(piece, PIECE)
            piece = z.unconsumed_tail
