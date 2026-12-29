# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What of one notification has arrived, kept over its attempts.

One send can be several: an email to each recipient, a Signal message to
each person, Telegram's long text and its picture. When one of them fails
the whole send counts as failed and is tried again. With a Record, what has
arrived isn't sent again: only what failed is.

  record = Record()                    # one notification, one destination
  record.attempt(ap, pictured)         # before each attempt
  ... the send ...                     # sending() is around each service's
                                       # send() (component.SendLog)
  record.arrived, record.missed, ...   # after it

The senders (sending.py) ask current(): done has what of it is there."""

from __future__ import annotations

import threading
import uuid
from typing import Any, Dict, List, Optional, Set

_here = threading.local()


class Service:
    """The part of a Record that is about one address."""

    def __init__(self, record: "Record") -> None:
        self.record = record
        self.done: Set[Any] = set()         # what has arrived (its keys)
        self.idents: Dict[str, str] = {}
        self.asked: Dict[str, int] = {}     # tries by recipient
        self.unsure: Dict[str, int] = {}    # those without an answer

    def ident(self, name: str) -> str:
        """An ID that stays the same over the attempts, for a service that
        takes a message with the same ID once."""
        return self.idents.setdefault(name, uuid.uuid4().hex)


class Record:
    def __init__(self) -> None:
        self._services: Dict[int, Service] = {}
        # Whether one of its recipients has the notification
        self.arrived = False
        # Each recipient has it apart from the others (email, Signal):
        # who still waits for it needn't hold up what comes after it
        self.apart = False
        # Who will never get it, and why (an address the server refuses)
        self.missed: Dict[str, str] = {}
        self.pictured = False
        # Each recipient's failure at this attempt, where it is known:
        # "later", "never" or "picture" (the message was refused, perhaps
        # for its picture)
        self.failures: List[str] = []
        # Telegram: one of its chats has no picture yet, and wouldn't take it
        self.picture_missed = False
        # A whole message was sent at this attempt, and no answer came:
        # nobody knows whether it is there (no_answer)
        self.unsure = False

    def attempt(self, ap: Any, pictured: bool) -> None:
        """The next sends of these services are this notification's."""
        self.pictured, self.failures = pictured, []
        self.picture_missed = self.unsure = False
        try:
            services = list(ap)
        except Exception:
            return
        for i, srv in enumerate(services):
            srv._pushraker_arrived = self._services.setdefault(
                i, Service(self))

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
    def picture_there(self) -> bool:
        """Telegram's picture arrived as a message of its own (a long
        text's), in every chat that still waits for its text."""
        return not self.picture_missed and any(k[0] == "picture" for s in self._services.values()
                   for k in s.done)


def current() -> Optional[Service]:
    """The record of the notification this thread is sending."""
    return getattr(_here, "service", None)


# So many attempts for a message that was sent whole each time and never
# answered: it may be there already, once for each of them
UNSURE_MOST = 3


def no_answer() -> None:
    """The message this thread has just sent whole wasn't answered."""
    service = current()
    if service is not None:
        service.record.unsure = True


def unsure_too_often(service: Optional[Service], who: str) -> bool:
    """After a send to one of several recipients that failed: whether it was
    the last that this one may get."""
    if service is None or not service.record.unsure:
        return False
    service.record.unsure = False
    service.unsure[who] = service.unsure.get(who, 0) + 1
    return service.unsure[who] >= UNSURE_MOST


def sending(srv: Any, send: Any, args: Any, kwargs: Any) -> Any:
    """One call of a service's send(), by its record (none: as always)."""
    _here.service = getattr(srv, "_pushraker_arrived", None)
    try:
        return send(*args, **kwargs)
    finally:
        _here.service = None
