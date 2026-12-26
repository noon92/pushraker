# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What of one notification has arrived, kept over its attempts.

One send can be several: an email to each recipient, a Signal message to
each person, a long text in pieces, Telegram's text and picture. When one
of them fails the whole send counts as failed and is tried again. With a
Record, what has arrived isn't sent again: only what failed is.

  record = Record()                    # one notification, one destination
  record.attempt(ap, pictured)         # before each attempt
  ... the send ...                     # sending() is around each service's
                                       # send() (component.AppriseLog)
  record.arrived, record.missed, ...   # after it

How it knows, by what sends:
- Pushraker's own senders (servicesend.py) ask current().
- Email: smtplib's sendmail(), wrapped once for the process, as answers.py
  wraps requests: it does something only in a thread that is sending a
  notification. It is the same under every Apprise version.
- Apprise's other services: Apprise's own list of who has it, where it
  keeps one (it is there for Apprise's own retries, and ends with a call:
  here it is the record's). An Apprise without one (1.2.0, the Creality
  Hi's): Telegram's calls are known by their address; for another service
  that says it reached somebody and then failed, `partly`: it isn't tried
  again, since nobody can tell who has it."""

from __future__ import annotations

import functools
import re
import smtplib
import threading
import uuid
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

import requests

# A mail server's answer, once connected. Apprise has one timeout for
# connecting and for all that follows, 15 s: a server that looks a message
# over for longer has it already when it is given up, and sent again.
# (component.SEND_READ_TIMEOUT, for those that aren't requests)
MAIL_TIMEOUT = 60.
# What a mail server says when it is busy, whatever the message holds
# (component.RX_REFUSED leaves the same out for the others: 408, 425, 429)
BUSY = (421, 450, 451)
RX_TELEGRAM = re.compile(r"/bot[^/]+/(send\w+)(?:\?|$)", re.I)
RX_CHAT = re.compile(rb'"chat_id": ?"?([^",}]+)|'
                     rb'name="chat_id"\r\n(?:[^\r\n]+\r\n)*\r\n([^\r\n]*)')
_here = threading.local()
_lock = threading.Lock()


def _tracker() -> Any:
    """Apprise's list of who has it (a context variable), or None."""
    try:
        from apprise.plugins import base
        return getattr(base, "_delivery_tracker", None)
    except Exception:
        return None


class Service:
    """The part of a Record that is about one Apprise service."""

    def __init__(self, record: "Record") -> None:
        self.record = record
        self.done: Set[Any] = set()         # what has arrived (its keys)
        self.known: Set[Any] = set()        # Apprise's own list
        self.idents: Dict[str, str] = {}
        self.asked: Dict[str, int] = {}     # tries by recipient
        self.begin()

    def begin(self) -> None:
        self.calls = 0                      # send() calls, this attempt
        self.seen: Dict[Any, int] = {}

    def ident(self, name: str) -> str:
        """An ID that stays the same over the attempts, for a service that
        takes a message with the same ID once."""
        return self.idents.setdefault(name, uuid.uuid4().hex)


class Record:
    def __init__(self) -> None:
        self._services: Dict[int, Service] = {}
        # Whether somebody has the notification (its text, at least)
        self.arrived = False
        # Each recipient has it apart from the others (email, Signal):
        # who still waits for it needn't hold up what comes after it
        self.apart = False
        # Somebody has it, and who doesn't can't be told
        self.partly = False
        # Who will never get it, and why (an address the server refuses)
        self.missed: Dict[str, str] = {}
        self._exact = False
        self.pictured = False
        # Each recipient's failure at this attempt, where it is known:
        # "later", "never" or "picture" (the message was refused, perhaps
        # for its picture)
        self.failures: List[str] = []

    def attempt(self, ap: Any, pictured: bool) -> None:
        """The next sends of this Apprise object's services are this
        notification's."""
        self.pictured, self.failures, self.partly = pictured, [], False
        try:
            services = list(ap)
        except Exception:
            return
        for i, srv in enumerate(services):
            mine = self._services.setdefault(i, Service(self))
            mine.begin()
            srv._pushraker_arrived = mine

    def moved(self, email: bool) -> "Record":
        """The record once its destination's address was changed: another
        channel has nothing yet; who has the email already still does."""
        if not email:
            return Record()
        self.missed = {}
        return self

    @property
    def over(self) -> bool:
        """Nobody is left whom another attempt could reach."""
        return bool(self.failures) and set(self.failures) == {"never"}

    @property
    def picture_refused(self) -> bool:
        return "picture" in self.failures

    @property
    def text_only(self) -> bool:
        """The text is there, its picture (a message of its own) isn't."""
        return self.arrived and not (self.apart or self.partly)

    @property
    def picture_there(self) -> bool:
        """Telegram's picture arrived as a message of its own (a long
        text's), as Apprise's list has it: (piece, (type, the key as
        text))."""
        return any(str(k[-1][-1]).startswith("('attachment'")
                   for s in self._services.values() for k in s.known)


def current() -> Optional[Service]:
    """The record of the notification this thread is sending."""
    return getattr(_here, "service", None)


@contextmanager
def _known(service: Service, tracker: Any) -> Iterator[None]:
    if tracker is None:
        yield
        return
    token = tracker.set(service.known)
    try:
        yield
    finally:
        tracker.reset(token)


def sending(srv: Any, send: Any, args: Any, kwargs: Any) -> Any:
    """One call of a service's send(), by its record (none: as always)."""
    _wrap()
    service = getattr(srv, "_pushraker_arrived", None)
    _here.mail = True
    if service is None:
        try:
            return send(*args, **kwargs)
        finally:
            _here.mail = False
    # A long text's pieces are a call each
    piece = ("piece", kwargs.get("index", service.calls))
    service.calls += 1
    if piece in service.done:
        _here.mail = False
        return True
    record = service.record
    tracker = _tracker()
    _here.service, _here.piece, _here.told = service, piece[1], 0
    _here.tracked = tracker is not None
    try:
        with _known(service, tracker):
            ok = send(*args, **kwargs)
        if ok:
            service.done.add(piece)
        elif tracker is None and _here.told and not record._exact:
            record.partly = record.arrived = True
        return ok
    finally:
        _here.service, _here.mail = None, False


def told(message: str) -> None:
    """What Apprise logs in this thread: each of its services says "Sent
    ..." for each one it reached."""
    if message.startswith("Sent ") and current() is not None:
        _here.told += 1


# ---- Telegram, by an Apprise without a list ------------------------------

def _telegram(request: Any) -> Optional[Tuple[Any, ...]]:
    service = current()
    if service is None or _here.tracked:
        return None
    m = RX_TELEGRAM.search(str(request.url or ""))
    if m is None:
        return None
    body = request.body or b""
    body = body.encode("utf-8", "replace") if isinstance(body, str) else body
    chat = RX_CHAT.search(body) if isinstance(body, bytes) else None
    key = (_here.piece, m.group(1).lower(),
           (chat.group(1) or chat.group(2)).strip() if chat else b"")
    service.seen[key] = n = service.seen.get(key, 0) + 1
    service.record._exact = True
    return key + (n,)


def before(request: Any) -> Tuple[Any, Optional[requests.Response]]:
    """(what after() needs, the answer when the message has arrived
    already) for a request that is about to be sent."""
    key = _telegram(request)
    service = current()
    if key is None or service is None or key not in service.done:
        return key, None
    answer = requests.Response()
    answer.status_code, answer.url, answer.request = 200, request.url, request
    answer._content = b'{"ok": true}'
    answer._content_consumed = True         # type: ignore[attr-defined]
    return key, answer


def after(key: Any, answer: Any) -> None:
    service = current()
    if key is None or service is None or answer.status_code != 200:
        return
    service.done.add(key)
    if key[1] == "sendmessage":
        service.record.arrived = True


# ---- email -----------------------------------------------------------------

def _never(code: int, text: Any) -> bool:
    """A mail server's 5xx is "never", its 4xx "later". (Some say 5xx with
    a 4.x.x behind it, which is "later" too.)"""
    return 500 <= code < 600 and not _said("", text).startswith("4.")


def _said(code: Any, text: Any) -> str:
    text = text.decode("utf-8", "replace") if isinstance(text, bytes) \
        else str(text or "")
    return f"{code} {' '.join(text.split())[:200]}".strip()


def _mail(real: Any, smtp: Any, from_addr: Any, to_addrs: Any, args: Any,
          kwargs: Any) -> Any:
    """One recipient's email (Apprise sends each their own)."""
    if smtp.sock is not None:
        smtp.sock.settimeout(max(smtp.sock.gettimeout() or 0., MAIL_TIMEOUT))
    service = current()
    if service is None:
        return real(smtp, from_addr, to_addrs, *args, **kwargs)
    record = service.record
    record._exact = record.apart = True
    who = to_addrs if isinstance(to_addrs, str) else ", ".join(to_addrs)
    key = ("mail", _here.piece, who)
    if key in service.done:
        return {}
    if who in record.missed:
        # (no word to the server: its answer would be the same)
        record.failures.append("never")
        code, _, text = record.missed[who].partition(" ")
        raise smtplib.SMTPRecipientsRefused(
            {who: (int(code), text.encode("utf-8"))})
    try:
        refused = real(smtp, from_addr, to_addrs, *args, **kwargs)
    except smtplib.SMTPRecipientsRefused as e:
        code, text = next(iter(e.recipients.values()), (0, b""))
        if _never(code, text):
            record.missed[who] = _said(code, text)
            record.failures.append("never")
        else:
            record.failures.append("later")
        raise
    except smtplib.SMTPResponseException as e:
        # The sender or the message. (A busy server's "try again later"
        # isn't about the picture: that stays for the next attempt)
        if record.pictured and e.smtp_code not in BUSY:
            record.failures.append("picture")
        elif not _never(e.smtp_code, e.smtp_error):
            record.failures.append("later")
        else:
            record.missed[who] = _said(e.smtp_code, e.smtp_error)
            record.failures.append("never")
        raise
    except Exception:
        record.failures.append("later")
        raise
    if not refused:
        service.done.add(key)
        record.arrived = True
    return refused


def _wrap() -> None:
    if getattr(smtplib.SMTP.sendmail, "pushraker", False):
        return
    with _lock:
        real = smtplib.SMTP.sendmail
        if getattr(real, "pushraker", False):
            return

        @functools.wraps(real)
        def sendmail(self: Any, from_addr: Any, to_addrs: Any,
                     *args: Any, **kwargs: Any) -> Any:
            if not getattr(_here, "mail", False):
                return real(self, from_addr, to_addrs, *args, **kwargs)
            return _mail(real, self, from_addr, to_addrs, args, kwargs)
        sendmail.pushraker = True           # type: ignore[attr-defined]
        smtplib.SMTP.sendmail = sendmail    # type: ignore[method-assign]
