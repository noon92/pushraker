# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Sends to a webhook's address exactly as it was entered: pjson://
(webhook.py has it).

In moonraker.conf an address can be written by hand (jsons: https): what is
after its ? are fields (:name=value), headers (+name=value) and what goes in
the address itself (-name=value):

  jsons://<server>/<path>?:event=complete&-key=abc

This file may be distributed under the terms of the GNU GPLv3 license."""

from __future__ import annotations

import contextlib
import json
import logging
import mimetypes
import os
import re
import threading
from typing import Any, Dict, Optional, Tuple
from urllib.parse import quote, unquote, urlsplit

from . import addresses, sending, services, web
from .webhook import SCHEMA, unpack

TIMEOUT = (10., 60.)      # connect, read: same as the component
log = logging.getLogger(sending.LOG)
# Sent on to a page that wants a login: the message isn't there
_LOGIN = re.compile(rb"<input[^>]+type\s*=\s*[\"']?password", re.I)


def _written(meta: Dict[str, Any]
             ) -> Tuple[str, Dict[str, str], Dict[str, str]]:
    """(the web address, Pushraker's fields, headers) of an address."""
    q = meta["qsd"]
    if meta["kind"] == SCHEMA:
        return unpack(q.get("at", "")), json.loads(
            unpack(q.get("fields", "")) or "{}"), {}
    ours = {c: {k[1:]: v for k, v in q.items() if k[:1] == c} for c in ":+-"}
    login = "" if not meta["user"] else quote(meta["user"], safe="") + ":" \
        + quote(meta["password"], safe="") + "@"
    at = sending.server(meta, meta["kind"] == "jsons").replace(
        "://", "://" + login, 1)
    query = "&".join(f"{quote(k, safe='')}={quote(v, safe='')}"
                     for k, v in ours["-"].items())
    return (at + (quote(meta["fullpath"], safe="/:@!$&'()*+,;=~") or "/")
            + ("?" + query if query else ""), ours[":"], ours["+"])


def _at(meta: Dict[str, Any]) -> Optional[str]:
    try:
        return addresses.host(urlsplit(_written(meta)[0]).hostname) or None
    except ValueError:
        return None


# Google Apps Script has run (this thread's request): it was sent on to read
# the result
_here = threading.local()


def _google(old: Any, new: Any) -> bool:
    return old.hostname == "script.google.com" and \
        new.hostname == "script.googleusercontent.com"


def _moved(method: str, code: int, old: str, new: str) -> bool:
    """Whether a webhook's 301, 302 or 303 says that its address is another
    one: the message isn't there then, and followed it would become a GET
    without it. Else it says where to read the result of a message that it
    has taken (Google Apps Script does, for each one)."""
    if method in ("GET", "HEAD"):
        return False
    a, b = urlsplit(old), urlsplit(new)
    if a.hostname == "script.google.com":
        # (its other one: a login)
        _here.taken = _google(a, b)
        return not _here.taken
    if code != 301 and a[:3] == b[:3]:
        # (the same page, to be read now: a form's usual thanks)
        return False
    return code == 301 or a.path.rstrip("/") == b.path.rstrip("/") or (
        a.hostname == b.hostname and a.scheme != b.scheme)


@sending.sender(SCHEMA, "json", "jsons", at=_at, stay=_moved)
def send(body: str, title: str, notify_type: Any, attach: Any,
         meta: Dict[str, Any]) -> bool:
    address, fields, headers = _written(meta)
    files = []
    path = sending.picture(attach)
    if path:
        files.append({
            "filename": os.path.basename(path), "base64": None,
            "mimetype": mimetypes.guess_type(path)[0]
            or "application/octet-stream"})
    data: Dict[str, Any] = {
        "version": "1.0", "title": title, "message": body,
        "attachments": files, "type": str(notify_type)}
    for k, v in fields.items():
        if meta["kind"] != SCHEMA and k in data:
            # (:message=text gives a field another name, :title= drops it)
            old = data.pop(k)
            if v:
                data[v] = old
        else:
            data[k] = v
    at = urlsplit(address)
    login, _, host = at.netloc.rpartition("@")
    auth: Any = None
    if login:
        user, _, word = login.partition(":")
        auth = (unquote(user).encode("utf-8"), unquote(word).encode("utf-8"))
    name = addresses.host(at.hostname)
    if ":" in name:
        name = f"[{name}]"
    where = f"{at.scheme}://{name}" + (f":{at.port}" if at.port else "") + (
        at.path or "/") + (f"?{at.query}" if at.query else "")
    _here.taken = False
    try:
        with open(path, "rb") if path else contextlib.nullcontext() as f:
            for x in files:
                x["base64"] = web.Base64(f)
            r = web.request(
                (meta["qsd"].get("method") or "POST").upper(), where,
                json=data, auth=auth, timeout=TIMEOUT,
                **sending.tls(meta),
                headers=dict(sending.AGENT, **dict(
                    {"Content-Type": "application/json"}, **headers)))
    except (web.RequestException, UnicodeError) as e:
        if _here.taken:
            return True
        log.warning("json webhook: %s", sending.why(e))
        return False
    if _here.taken:
        return True
    if 200 <= r.status_code < 300 and not (
            getattr(r, "sent_on", False) and _LOGIN.search(r.content)):
        return True
    if 200 <= r.status_code < 400:
        log.warning("json webhook: %s", services.cause("moved"))
        return False
    log.warning("Failed to send JSON notification: error=%d.", r.status_code)
    return False
