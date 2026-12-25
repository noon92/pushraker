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

import functools
import http.client
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator

from requests.adapters import HTTPAdapter
from requests.exceptions import ConnectionError as AnswerError

LIMIT = 64 * 1024
PIECE = 4096
# An answer's text, at the very most: a server that sends a byte now and
# then (an event stream's address) never runs into the read timeout, and
# would keep its sending thread for ever. Every destination shares a few
# of those threads
WITHIN = 30.
_here = threading.local()
_lock = threading.Lock()


@contextmanager
def limited() -> Iterator[None]:
    """Requests made by this thread meanwhile: their answers cut at
    LIMIT."""
    _wrap()
    before = getattr(_here, "on", False)
    _here.on = True
    try:
        yield
    finally:
        _here.on = before


def limit(ap: Any) -> None:
    """Every service of an Apprise object sends with its answers
    limited (its send() runs in a thread of its own)."""
    for service in ap:
        service.send = _limited_send(service.send)


def _limited_send(send: Any) -> Any:
    @functools.wraps(send)
    def run(*args: Any, **kwargs: Any) -> Any:
        with limited():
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
            # Not packed: a small answer could unpack into a huge one
            request.headers["Accept-Encoding"] = "identity"
            answer = real(self, request, *args, **kwargs)
            _cut(answer)
            return answer
        send.pushraker = True       # type: ignore[attr-defined]
        HTTPAdapter.send = send     # type: ignore[method-assign]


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
