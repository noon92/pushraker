# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

# Sends to ntfy (settings.row_url makes the address):
#
#   pntfy://<host[:port]>/<topic>?secure=yes&priority=high
#       &actions=<ntfy actions>&token=<tk_…>   (or &user=…&pass=…)
#
# It publishes as ntfy documents it: POST (or PUT with the picture) to
# <server>/<topic>, title, message, priority and actions as query
# parameters, the token as "Authorization: Bearer". In moonraker.conf an
# address can be written by hand, with the login before the server:
#
#   ntfys://<user>:<password>@<host>/<topic>?priority=high    (ntfy://: http)
#
# This file may be distributed under the terms of the GNU GPLv3 license.

from __future__ import annotations
import base64
import logging
import os
from typing import Any, Dict, Optional

import requests

from . import answers, sending, services

SCHEMA = "pntfy"
TIMEOUT = (10., 60.)      # connect, read: same as the component
MESSAGE_MAX = 4096
log = logging.getLogger(sending.LOG)


def request(meta: Dict[str, Any], body: str, title: str,
            attach: Any) -> Dict[str, Any]:
    """What to send, as requests' keyword arguments (method, url, params,
    headers, and the picture's path): kept apart for the tests."""
    qsd = meta["qsd"]
    secure = meta["kind"] == "ntfys" or meta["kind"] == SCHEMA and \
        qsd.get("secure", "yes") == "yes"
    topic = meta["fullpath"].strip("/")
    url = f"{sending.server(meta, secure)}/{topic}"
    params: Dict[str, str] = {}
    if title:
        params["title"] = title
    for key in ("priority", "actions", "tags", "click", "delay", "email") \
            + (() if sending.picture(attach) else ("attach",)):
        if qsd.get(key):
            params[key] = qsd[key]
    headers = {"User-Agent": "pushraker"}
    user = qsd.get("user") or meta["user"]
    word = qsd.get("pass") or meta["password"]
    token = qsd.get("token") or (
        user if user.startswith("tk_") and not word else "")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    elif user:
        headers["Authorization"] = "Basic " + base64.b64encode(
            f"{user}:{word}".encode("utf-8")).decode("ascii")
    path = sending.picture(attach)
    text = (body or "")[:MESSAGE_MAX]
    if path:
        params["message"] = text
        params["filename"] = os.path.basename(path)
        return {"method": "PUT", "url": url, "params": params,
                "headers": headers, "path": path}
    return {"method": "POST", "url": url, "params": params,
            "headers": headers, "data": text.encode("utf-8")}


def _at(meta: Dict[str, Any]) -> Optional[str]:
    return sending.its_host(meta) if meta["fullpath"].strip("/") else None


@sending.sender(SCHEMA, "ntfy", "ntfys", at=_at, stay=True)
def send(body: str, title: str, notify_type: Any, attach: Any,
         meta: Dict[str, Any]) -> bool:
    req = request(meta, body, title, attach)
    path = req.pop("path", None)
    method = req.pop("method")
    try:
        if path:
            with open(path, "rb") as f:
                r = requests.request(method, data=f, timeout=TIMEOUT,
                                     **sending.tls(meta), **req)
        else:
            r = requests.request(method, timeout=TIMEOUT,
                                 **sending.tls(meta), **req)
    except requests.RequestException as e:
        log.warning("ntfy: %s", sending.why(e))
        return False
    if r.status_code == 200:
        # (the message as JSON, its id in it; from the very first versions,
        # 1.0 to 1.2, an empty answer)
        no = answers.refused(r, "empty", has="id")
        if no:
            log.warning("ntfy: %s", services.cause(no))
        return not no
    code = r.status_code
    try:
        code = int(r.json().get("code") or code)
    except (ValueError, AttributeError, TypeError):
        pass
    # (the form short_cause reads the number from)
    log.warning("Failed to send ntfy notification: error=%d.", code)
    return False
