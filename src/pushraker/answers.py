# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What a destination answers, never whole in memory.

requests keeps a whole answer in memory before anyone looks at it. A wrong
address (a camera's stream, a file) can answer with hundreds of megabytes,
in Moonraker's own process on a printer. Here only the start of an answer
is read, which is all any service needs: LIMIT.

limit(ap) does it for one Apprise object's services, Apprise's own and
Pushraker's (ntfy.py, discord.py). requests has no setting for it, so
its adapter's send() is wrapped once for the process; the wrap does
something only in a thread that is inside a send of such a service. All
else (Moonraker's own [notifier], which shares Apprise and requests) gets
its answers as always."""

from __future__ import annotations

import base64
import email.utils
import functools
import http.client
import logging
import re
import socket
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator, Sequence
from urllib.parse import urljoin, urlsplit

from requests.adapters import HTTPAdapter
from requests.exceptions import ConnectionError as AnswerError
from urllib3.connection import HTTPConnection

from . import arrived, within

LIMIT = 64 * 1024
PIECE = 4096
# An answer's text, at the very most: a server that sends a byte now and
# then (an event stream's address) never runs into the read timeout, and
# would keep its sending thread for ever. Every destination shares a few
# of those threads. Its first lines have as long, from when the message is
# sent (however long that takes: a picture over a slow connection)
WITHIN = 30.
# What a server that can't take it now may say with one of these: how long
# to wait. Apprise doesn't pass it on, so it goes where its messages go
# (component.AppriseLog), and wait_of() reads it there
WAIT_CODES = (408, 425, 429, 500, 502, 503, 504)
WAIT_SAID = "Retry-After: "
_here = threading.local()
_lock = threading.Lock()


def _say_wait(answer: Any) -> None:
    """The answer's Retry-After (seconds, or a date), as seconds."""
    said = str(answer.headers.get("Retry-After") or "").strip()
    if answer.status_code not in WAIT_CODES or not said:
        return
    if not said.isdigit():
        try:
            at = email.utils.parsedate_to_datetime(said).timestamp()
        except (TypeError, ValueError, OverflowError):
            return
        said = str(max(0, round(at - time.time())))
    logging.getLogger("apprise").debug("%s%s", WAIT_SAID, said[:9])


def wait_of(messages: Sequence[str]) -> float:
    """The seconds a failed send's server asked to wait; 0: it didn't."""
    return max((float(m.group(1)) for m in (
        re.fullmatch(re.escape(WAIT_SAID) + r"(\d+)", x) for x in messages)
        if m), default=0.)


@contextmanager
def limited(stay: bool = False) -> Iterator[None]:
    """Requests made by this thread meanwhile: their answers cut at
    LIMIT. stay: a message sent on to another address as a GET (http
    to https) hasn't arrived there, whatever that answers."""
    _wrap()
    before = getattr(_here, "on", False), getattr(_here, "stay", False)
    _here.on, _here.stay = True, stay
    try:
        yield
    finally:
        _here.on, _here.stay = before


def limit(ap: Any) -> None:
    """Every service of an Apprise object sends with its answers
    limited (its send() runs in a thread of its own)."""
    for service in ap:
        # (a webhook may answer so once it has the message: Google's do)
        service.send = _limited_send(service.send, str(getattr(
            service, "service_name", "")).lower().startswith(
                ("ntfy", "gotify")))


def _limited_send(send: Any, stay: bool = False) -> Any:
    @functools.wraps(send)
    def run(*args: Any, **kwargs: Any) -> Any:
        with limited(stay):
            return send(*args, **kwargs)
    return run


def _wrap() -> None:
    with _lock:
        real = HTTPAdapter.send
        if getattr(real, "pushraker", False):
            return

        @functools.wraps(real)
        def send(self: Any, request: Any, *args: Any, **kwargs: Any) -> Any:
            if not getattr(_here, "on", False):
                return real(self, request, *args, **kwargs)
            # (a message that arrived at an earlier attempt: not again)
            key, answer = arrived.before(request)
            if answer is not None:
                return answer
            # Not packed: a small answer could unpack into a huge one
            request.headers["Accept-Encoding"] = "identity"
            # (ntfy's buttons: a header can't have a name in Russian)
            said = request.headers.get("X-Actions")
            if isinstance(said, str) and not said.isascii():
                request.headers["X-Actions"] = "=?UTF-8?B?%s?=" % \
                    base64.b64encode(said.encode("utf-8")).decode("ascii")
            answer = real(self, request, *args, **kwargs)
            if getattr(_here, "stay", False) and (
                    answer.status_code in (301, 302, 303)
                    or _elsewhere(request, answer)):
                answer.headers.pop("Location", None)
            _say_wait(answer)
            _cut(answer)
            arrived.after(key, answer)
            return answer
        send.pushraker = True       # type: ignore[attr-defined]
        HTTPAdapter.send = send     # type: ignore[method-assign]
        begin = HTTPConnection.getresponse

        @functools.wraps(begin)
        def getresponse(self: Any, *args: Any, **kwargs: Any) -> Any:
            if not getattr(_here, "on", False):
                return begin(self, *args, **kwargs)
            with within.Limit(WITHIN) as limit:
                limit.on(self.sock)
                try:
                    answer = begin(self, *args, **kwargs)
                except (OSError, http.client.HTTPException):
                    if not limit.late:
                        raise
                if limit.late:
                    # (as a server that says nothing at all; lines cut off
                    # look like all there were)
                    raise socket.timeout("timed out")
                return answer
        HTTPConnection.getresponse = getresponse    # type: ignore


def _elsewhere(request: Any, answer: Any) -> bool:
    """Sent on to another host with Gotify's token: it is in a header of its
    own, which requests would take along (a login it takes off itself)."""
    to = answer.headers.get("Location")
    if not to or "X-Gotify-Key" not in request.headers:
        return False
    try:
        return urlsplit(urljoin(request.url, to)).hostname != \
            urlsplit(request.url).hostname
    except ValueError:
        return True


def _cut(answer: Any) -> None:
    """Read the start of the answer, as requests would the whole of it,
    for WITHIN at most: after that the send has failed."""
    got = b""
    late = False
    until = time.monotonic() + WITHIN
    try:
        for piece in _pieces(answer):
            got += piece
            if len(got) >= LIMIT:
                break
            late = time.monotonic() > until
            if late:
                break
    finally:
        # (cut off or failed: the connection isn't used again)
        answer.raw.close()
        answer.raw.release_conn()
    if late:
        raise AnswerError(f"no whole answer within {WITHIN:.0f} seconds")
    answer._content = got[:LIMIT]
    answer._content_consumed = True


def _pieces(answer: Any) -> Iterator[bytes]:
    """The answer as it comes in: each piece what one read of the
    connection brought, so that a slow answer is seen to be slow
    (iter_content waits for a full PIECE, which a trickle fills in an
    hour). Where the connection can't be read that way, or the answer
    is packed all the same, iter_content."""
    read1 = getattr(getattr(answer.raw, "_fp", None), "read1", None)
    packed = str(answer.headers.get("Content-Encoding") or "identity")
    if read1 is None or packed.lower() != "identity":
        yield from answer.iter_content(PIECE)
        return
    try:
        while True:
            piece = read1(PIECE)
            if not piece:
                return
            yield piece
    except (OSError, http.client.HTTPException) as e:
        # (as requests names what goes wrong while an answer is read)
        raise AnswerError(e)
