# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Sends to a webhook's address exactly as it was entered: pjson://
(webhook.py says when, and has the address).

This file may be distributed under the terms of the GNU GPLv3 license."""

from __future__ import annotations

import base64
import json
import logging
import mimetypes
import os
from typing import Any, Dict
from urllib.parse import unquote, urlsplit

import requests

from . import addresses, compat
from .webhook import SCHEMA, unpack

TIMEOUT = (10., 60.)      # connect, read: same as the component
log = logging.getLogger("apprise")


def _why(e: Exception) -> str:
    # requests puts the address in its exception's text: only the kind
    low = str(e).lower()
    if isinstance(e, requests.Timeout):
        return "timed out"
    if isinstance(e, requests.exceptions.SSLError):
        return "SSL error"
    if "refused" in low:
        return "connection refused"
    if "resolve" in low or "getaddrinfo" in low or "not known" in low:
        return "failed to resolve"
    return "could not connect"


@compat.sender(SCHEMA, "webhook")
def send(body: str, title: str, notify_type: Any, attach: Any,
         meta: Dict[str, Any], *args: Any, **kwargs: Any) -> bool:
    qsd = meta.get("qsd") or {}
    address = unpack(qsd.get("at", ""))
    files = []
    for a in attach or []:
        path = a.path if hasattr(a, "path") else str(a)
        if not path or not os.path.exists(path):
            continue
        with open(path, "rb") as f:
            files.append({
                "filename": os.path.basename(path),
                "base64": base64.b64encode(f.read()).decode("ascii"),
                "mimetype": mimetypes.guess_type(path)[0]
                or "application/octet-stream"})
    data: Dict[str, Any] = {
        "version": "1.0", "title": title, "message": body,
        "attachments": files,
        "type": str(getattr(notify_type, "value", notify_type))}
    data.update(json.loads(unpack(qsd.get("fields", "")) or "{}"))
    at = urlsplit(address)
    login, _, host = at.netloc.rpartition("@")
    auth = None
    if login:
        user, _, word = login.partition(":")
        auth = (unquote(user).encode("utf-8"), unquote(word).encode("utf-8"))
    name = addresses.host(at.hostname)
    if ":" in name:
        name = f"[{name}]"
    where = f"{at.scheme}://{name}" + (f":{at.port}" if at.port else "") + (
        at.path or "/") + (f"?{at.query}" if at.query else "")
    try:
        r = requests.post(
            where, data=json.dumps(data), auth=auth, timeout=TIMEOUT,
            headers={"User-Agent": "Apprise",
                     "Content-Type": "application/json"})
    except (requests.RequestException, UnicodeError) as e:
        log.warning("json webhook: %s", _why(e))
        return False
    if 200 <= r.status_code < 300:
        return True
    log.warning("Failed to send JSON notification: error=%d.", r.status_code)
    return False
