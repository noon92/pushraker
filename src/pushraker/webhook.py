# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A webhook at an address that Apprise's own json:// would change on the
way: it takes one of ?a=1&a=2, reads a + as something else, joins a // and
can't send to a name with letters outside ASCII. For those there is a sender
of Pushraker's own (webhooksend.py; settings.webhook_url chooses): the same
message, to the address exactly as it was entered.

  pjson://webhook?at=<the address, base64>&fields=<Pushraker's, JSON, base64>

This file may be distributed under the terms of the GNU GPLv3 license."""

from __future__ import annotations

import base64
import json
import re
from typing import Dict

SCHEMA = "pjson"
# What json:// sends on exactly as it is: a plain host, path and query, no
# parameter twice
_PLAIN = re.compile(r"https?://(?:[A-Za-z0-9._~-]+:[A-Za-z0-9._~-]+@)?"
                    r"[A-Za-z0-9.-]+(?::[0-9]+)?((?:/[A-Za-z0-9._~-]+)*/?)"
                    r"(?:\?([A-Za-z0-9._~=&%-]*))?")


def plain(address: str) -> bool:
    """Whether Apprise's own json:// brings it there unchanged."""
    m = _PLAIN.fullmatch(address)
    if not m:
        return False
    names = [x.partition("=")[0] for x in (m.group(2) or "").split("&") if x]
    return len(names) == len(set(names)) and "=" in (m.group(2) or "=")


def _pack(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode(
        "ascii").rstrip("=")


def unpack(text: str) -> str:
    return base64.urlsafe_b64decode(
        text + "=" * (-len(text) % 4)).decode("utf-8")


def url(address: str, fields: Dict[str, str]) -> str:
    return (f"{SCHEMA}://webhook?at={_pack(address)}"
            f"&fields={_pack(json.dumps(fields, ensure_ascii=False))}")


def address_of(sender_url: str) -> str:
    """The webhook's address in one of these ("": it isn't one)."""
    m = re.match(SCHEMA + r"://webhook\?at=([A-Za-z0-9_-]+)", sender_url)
    return unpack(m.group(1)) if m else ""
