# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Sends to Telegram, Pushover and Gotify, as each one's own documentation
says (settings.row_url makes the addresses):

  tgram://<bot token>/<chat[:topic]>?silent=yes
  pover://<user key>@<app token>[/<device>]?priority=1&url=...&url_title=...
  gotify://<server[:port]>[/<path>]/<app token>?priority=high
      &format=markdown                                      (gotifys: https)

Nothing logged holds an address: a token can be in it (requests puts the
address in its exceptions, so only the kind of failure is logged)."""

from __future__ import annotations

import html
import logging
import mimetypes
import os
import re
from typing import Any, Dict, Union

import requests

from . import answers, arrived, sending
from .sending import why

log = logging.getLogger(sending.LOG)
TIMEOUT = (10., 60.)      # connect, read: same as the component


def _post(label: str, url: str, move: bool = False, **kw: Any) -> bool:
    """Whether a message arrived; else why goes to the log. move: it may be
    sent on to another address (answers.limited says how far). Else never:
    that would hand the token to it."""
    kw["headers"] = dict(sending.AGENT, **kw.get("headers", {}))
    try:
        r = requests.post(url, timeout=TIMEOUT, allow_redirects=move, **kw)
    except requests.RequestException as e:
        log.warning("%s: %s", label, why(e))
        return False
    if r.status_code == 200:
        return True
    try:
        got = r.json()
    except ValueError:
        got = None
    got = got if isinstance(got, dict) else {}
    # (its own words, "chat not found")
    said = got.get("description") or got.get("errors")
    if said:
        log.info("%s answered: %s", label, str(said)[:200])
    more = got.get("parameters")
    if isinstance(more, dict):
        # (Telegram says there how long to wait)
        answers.say_wait(r.status_code, more.get("retry_after"))
    # (the form short_cause reads the number from)
    log.warning("Failed to send %s notification: error=%d.", label,
                r.status_code)
    return False


# ---- Telegram --------------------------------------------------------------

TELEGRAM = "https://api.telegram.org/bot"
CAPTION_MAX = 1024          # the text of a message with a picture
PHOTO_MAX = 10_000_000      # larger ones are sent as a file
FILE_MAX = 50_000_000
# How a file is sent, by the start of its kind; the last is any other
WAYS = (("image/gif", "sendAnimation", "animation"),
        ("image/", "sendPhoto", "photo"),
        ("video/mp4", "sendVideo", "video"),
        ("", "sendDocument", "document"))


def visible(text: str) -> int:
    """A Telegram text's length as it counts it: without its tags."""
    return len(html.unescape(re.sub(r"<[^>]+>", "", text)).encode(
        "utf-16-le")) // 2


@sending.sender("tgram")
def telegram(body: str, title: str, notify_type: Any, attach: Any,
             meta: Dict[str, Any]) -> bool:
    """title and body are HTML (component._telegram_prepare). A text too
    long for a picture's comes after the picture, as a message of its own."""
    text = re.sub(r"\r*\n[\r\n]+", "\r\n",
                  f"<b>{title}</b>\r\n{body}" if title else body)
    path = sending.picture(attach)
    size = os.path.getsize(path) if path else 0
    if size > FILE_MAX:
        log.warning("Telegram: the picture is too large")
        return False
    q = meta["qsd"]
    sent = arrived.current()
    done = sent.done if sent else set()

    def ask(what: str, **kw: Any) -> bool:
        return _post("Telegram", f"{TELEGRAM}{meta['netloc']}/{what}", **kw)
    ok = True
    for place in filter(None, meta["fullpath"].split("/")):
        chat, _, topic = place.partition(":")
        to: Dict[str, Any] = {"chat_id": _number(chat)}
        if topic:
            to["message_thread_id"] = _number(topic)
        short = len(text) < CAPTION_MAX
        if path and ("picture", place) not in done:
            kind = str(mimetypes.guess_type(path)[0])
            what, field = next(x[1:] for x in WAYS if kind.startswith(x[0]))
            if what == "sendPhoto" and size > PHOTO_MAX:
                what, field = WAYS[-1][1:]
            data = dict(to, title=os.path.basename(path))
            if short:
                data.update(caption=text, parse_mode="HTML",
                            show_caption_above_media=q.get(
                                "content") == "before")
            with open(path, "rb") as f:
                there = ask(what, data=data, files={
                    field: (os.path.basename(path), f)})
            if not there:
                ok = False
                continue
            if short:
                continue
            # (not again when only the text fails)
            done.add(("picture", place))
        if ("text", place) not in done:
            if ask("sendMessage", json=dict(
                    to, text=text, parse_mode="HTML",
                    disable_notification=q.get("silent") == "yes",
                    disable_web_page_preview=q.get("preview") != "yes")):
                done.add(("text", place))
            else:
                ok = False
    return ok


def _number(text: str) -> Union[int, str]:
    """A chat's or topic's number; a channel's name stays one."""
    return int(text) if re.fullmatch(r"-?\d+", text) else text


# ---- Pushover --------------------------------------------------------------

PUSHOVER = "https://api.pushover.net/1/messages.json"
# (by the first letter: in an address written by hand in moonraker.conf)
PUSHOVER_NAMES = {"l": "-2", "m": "-1", "n": "0", "h": "1", "e": "2"}
PICTURE_MAX = 5242880


@sending.sender("pover")
def pushover(body: str, title: str, notify_type: Any, attach: Any,
             meta: Dict[str, Any]) -> bool:
    """https://pushover.net/api"""
    q = meta["qsd"]
    level = q.get("priority") or "0"
    level = PUSHOVER_NAMES.get(level[0].lower(), level)
    if level not in PUSHOVER_NAMES.values():
        level = "0"
    data = {"token": meta["host"], "user": meta["user"], "title": title,
            "message": body, "priority": level,
            "device": ",".join(filter(None, meta["fullpath"].split("/")))
            or "ALL_DEVICES",
            # (it has always been this one, whatever the user's own is)
            "sound": q.get("sound") or "pushover"}
    data.update({k: q[k] for k in ("url", "url_title", "html") if q.get(k)})
    if level == "2":
        # (needed with it: again every 15 minutes, for an hour)
        data.update(retry=q.get("interval") or "900",
                    expire=q.get("expire") or "3600")
    path = sending.picture(attach)
    kind = str(mimetypes.guess_type(path or "")[0])
    if path and not kind.startswith("image/"):
        path = None             # (it takes pictures only)
    # (the token is in the form too: that is the one its API documents)
    auth = (meta["host"], "")
    if path is None:
        return _post("Pushover", PUSHOVER, auth=auth, data=data)
    if not 0 < os.path.getsize(path) <= PICTURE_MAX:
        log.warning("Pushover: the picture is too large")
        return False
    with open(path, "rb") as f:
        return _post("Pushover", PUSHOVER, auth=auth, data=data, files={
            "attachment": (os.path.basename(path), f)})


# ---- Gotify ----------------------------------------------------------------

# (by the first letter; a number is brought down to one of these)
GOTIFY_LEVELS = {"l": 0, "m": 3, "n": 5, "h": 8, "e": 10}


@sending.sender("gotify", "gotifys", at=sending.its_host, stay=True)
def gotify(body: str, title: str, notify_type: Any, attach: Any,
           meta: Dict[str, Any]) -> bool:
    """https://gotify.net/api-docs, .../docs/msgextras: a message carries no
    picture."""
    path, _, token = meta["fullpath"].rstrip("/").rpartition("/")
    level = meta["qsd"].get("priority") or "normal"
    said: Dict[str, Any] = {
        "title": title, "message": body, "priority": max(
            x for x in GOTIFY_LEVELS.values() if x <= int(level))
        if level.isdigit() else GOTIFY_LEVELS.get(level[0].lower(), 5)}
    if meta["qsd"].get("format") == "markdown":
        said["extras"] = {
            "client::display": {"contentType": "text/markdown"}}
    return _post(
        "Gotify", sending.server(meta, meta["kind"] == "gotifys")
        + f"{path.rstrip('/')}/message", move=True,
        headers={"X-Gotify-Key": token}, json=said)
