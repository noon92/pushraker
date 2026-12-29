# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Addresses as people type them: which are right, and how they are stored.
One place for every server, link and email address, so that what one field
takes, the others take too.

Each function gives the address as it is stored, or "" when it isn't one.

This file may be distributed under the terms of the GNU GPLv3 license."""

from __future__ import annotations

import ipaddress
import re
import unicodedata
from typing import Any, List, Optional
from urllib.parse import SplitResult, urlsplit

# (an underscore isn't in the standard, and is in many a Docker name)
_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9_-]{0,61}[A-Za-z0-9])?")
# A path as it goes into an address
_PATH = re.compile(r"(?:[A-Za-z0-9._~!$&'()*+,;=:@/-]|%[0-9A-Fa-f]{2})*")
# (one may have an apostrophe, but the versions up to 0.5.0b4 sent an email
# for o'brien@... to brien@..., somebody else: refused as long as one of
# them can be put back)
_LOCAL = re.compile(r"[A-Za-z0-9.!#$%&*+/=?^_`{|}~-]{1,64}")
# What a copy brings along unseen, at either end or inside. (Not the joiners
# U+200C and U+200D: Persian and Hindi are written with them, and a name
# without them is another name)
_UNSEEN = re.compile("[\u00ad\u200b\u200e\u200f\u202a-\u202e\u2060-\u2064"
                     "\u2066-\u2069\ufeff]")


def seen(text: Any) -> str:
    """The text without what can't be seen in it, and without the spaces
    round it (a no-break space is one)."""
    return _UNSEEN.sub("", str(text or "")).strip()


def _ascii(label: str) -> str:
    """A part of a server's name as the internet has it (xn--...), by today's
    rules, as browsers do. (By Python's own, older ones straße.example is
    strasse.example: somebody else's.) "?": it can't be one."""
    def even(text: str) -> str:
        return unicodedata.normalize("NFKC", text)
    # (letter by letter: a capital sigma is the same at a word's end)
    label = even("".join(c.lower() for c in even(label.replace("\xad", ""))))
    if label.isascii():
        return label
    if any(unicodedata.category(c)[0] not in "LMN" and c not in
           "-\u200c\u200d\xb7\u30fb" for c in label) or label[0] == "-" \
            or label[-1] == "-" or unicodedata.category(label[0])[0] == "M":
        return "?"
    return "xn--" + label.encode("punycode").decode("ascii")


def host(name: Any) -> str:
    """A server's name or IP address (an IPv6 one with or without its
    brackets; stored without). A name with letters outside ASCII is stored
    as the internet has it (xn--...)."""
    name = str(name or "").strip()
    if name.startswith("[") and name.endswith("]"):
        name = name[1:-1]
        if ":" not in name:
            return ""
    if ":" in name:
        try:
            return str(ipaddress.IPv6Address(name))
        except ValueError:
            return ""
    if not name.isascii():
        name = ".".join(_ascii(x) for x in re.split(
            "[.\u3002\uff0e\uff61]", name))
    parts = name.rstrip(".").split(".")
    if len(name) > 253 or name.endswith("..") or not all(
            _LABEL.fullmatch(p) for p in parts):
        return ""
    if parts[-1].isdigit():
        # (192.168.1.300: no name ends in a number, so it was to be this)
        try:
            return str(ipaddress.IPv4Address(name))
        except ValueError:
            return ""
    return name


def _split(text: str) -> Optional[SplitResult]:
    if not re.match(r"(?i)https?://", text) or re.search(r"\s", text):
        return None
    try:
        at = urlsplit(text)
        if at.port == 0:            # (raises for one over 65535)
            return None
    except ValueError:
        return None
    return at


def _start(at: SplitResult) -> str:
    """scheme://host:port, "" when the host isn't one."""
    name = at.netloc.rpartition("@")[2]
    if not name.startswith("["):
        name, colon, port = name.partition(":")
        if colon and not port:
            return ""
    else:
        name = name.partition("]")[0] + "]"
    name = host(name)
    if not name:
        return ""
    name = f"[{name}]" if ":" in name else name
    return f"{at.scheme}://{name}" + (f":{at.port}" if at.port else "")


def has_login(text: Any) -> bool:
    """Whether a login was typed into it (http://me:secret@server)."""
    return bool(re.match(r"\s*[A-Za-z][A-Za-z0-9+.-]*://[^/?#\s]*@",
                         str(text or "")))


def server(text: Any, path: bool = True) -> str:
    """A server's http(s) address, without the / at its end. path: it may
    be under one (behind a proxy)."""
    at = _split(seen(text))
    if at is None or at.query or at.fragment or "@" in at.netloc:
        return ""
    tail = at.path.rstrip("/")
    if tail and (not path or not _PATH.fullmatch(tail)):
        return ""
    start = _start(at)
    return start + tail if start else ""


def port_wrong(text: Any) -> bool:
    """Whether its port is what is wrong with it."""
    m = re.match(r"(?i)https?://(?:\[[^\]]*\]|[^/:?#]*):(\d+)(?:[/?#]|$)",
                 seen(text))
    return m is not None and not 0 < int(m.group(1)) < 65536


def link(text: Any) -> str:
    """An http(s) address to open in a browser: its path and query as they
    were typed. No login in it: it goes out with every notification."""
    text = seen(text)
    at = _split(text)
    if at is None or "@" in at.netloc:
        return ""
    start = _start(at)
    if not start:
        return ""
    tail = text[text.index("://") + 3 + len(at.netloc):]
    return start + (tail if tail[:1] in ("", "/") else "/" + tail)


def email(text: Any) -> str:
    """An email address, also out of "Name <address>": one that can be sent
    to. (Letters outside ASCII before the @: most mail servers can't.)"""
    text = seen(text)
    m = re.fullmatch(r"[^<>]*<([^<>]+)>", text)
    if m:
        text = m.group(1).strip()
    text = re.sub(r"(?i)^mailto:", "", text)
    local, at, name = text.rpartition("@")
    if not at or not _LOCAL.fullmatch(local) or local[0] == "." \
            or local[-1] == "." or ".." in local:
        return ""
    # (one + with something on both sides of it: as _LOCAL's apostrophe)
    if "+" in local and not all(local.split("+")) or local.count("+") > 1:
        return ""
    name = host(name)
    # (a mail address has a name with a dot, which is no IP address)
    if not name or "." not in name.rstrip(".") or "_" in name or \
            ":" in name or name.rstrip(".").rpartition(".")[2].isdigit():
        return ""
    return f"{local}@{name.rstrip('.')}"


def email_unsendable(text: Any) -> bool:
    """Whether one is right but for a character before the @ that nothing
    can be sent to."""
    local, _, name = seen(text).rpartition("@")
    return bool(re.search(r"[^\x00-\x7f]|['+]", local)
                and email("x@" + name))


def sendable(text: Any) -> List[str]:
    """Those of several that can be sent to."""
    return [x for x in map(email, emails(text).split(", ")) if x]


def emails(text: Any) -> str:
    """Several, as they are stored: separated by commas (a ; will do). What isn't one stays as it was typed."""
    out = [re.sub(r'^\s*"[^"]*"\s*(?=<)', "", x) for x in re.split(
        r"""[,;](?=(?:[^"]*"[^"]*")*[^"]*$)""", str(text or ""))]
    return ", ".join(email(x) or seen(x) for x in out if seen(x))
