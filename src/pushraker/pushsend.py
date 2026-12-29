# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Sends to Telegram, Pushover and Gotify, as each one's own documentation
says (settings.row_url makes the addresses):

  tgram://<bot token>/<chat[:topic]>[/<chat>...]?silent=yes
  pover://<user key>@<app token>[/<device>]?priority=1&url=...&url_title=...
  gotify://<server[:port]>[/<path>]/<app token>?priority=high
      &format=markdown                                      (gotifys: https)

Nothing logged holds an address: a token can be in it (only the kind of a
failure is)."""

from __future__ import annotations

import html
import logging
import mimetypes
import os
import re
from typing import Any, Callable, Dict, List, Optional, Union

from . import answers, arrived, i18n, sending, services, web
from .sending import why

log = logging.getLogger(sending.LOG)
TIMEOUT = (10., 60.)      # connect, read: same as the component


def _post(label: str, url: str, move: bool = False,
          failed: Callable[[Dict[str, Any]], Any] = lambda x: x.get("error"),
          **kw: Any) -> bool:
    """Whether a message arrived; else why goes to the log. move: it may be
    sent on to another address (answers.limited says how far). Else never:
    that would hand the token to it. failed: whether its answer
    says that it did."""
    kw["headers"] = dict(sending.AGENT, **kw.get("headers", {}))
    try:
        r = web.post(url, timeout=TIMEOUT, allow_redirects=move, **kw)
    except web.RequestException as e:
        log.warning("%s: %s", label, why(e))
        return False
    no = "moved" if 300 <= r.status_code < 400 else ""
    if 200 <= r.status_code < 300:
        no = answers.refused(r, failed)
        if not no:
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
    if no:
        log.warning("%s: %s", label, services.cause(no))
        return False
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


# The chat of a bot's owner, for an address without one: {token: chat}
_owners: Dict[str, int] = {}


def _places(meta: Dict[str, Any]) -> List[str]:
    return [x for x in meta["fullpath"].split("/") if x]


def _owner(token: str) -> str:
    """Whoever wrote to the bot first of those it still knows, as it was
    always done for an address without a chat; "": nobody."""
    if token not in _owners:
        try:
            r = web.get(f"{TELEGRAM}{token}/getUpdates", params={"limit": 10},
                        headers=sending.AGENT, timeout=TIMEOUT,
                        allow_redirects=False)
            found = [x["message"]["from"]["id"] for x in r.json()["result"]
                     if "from" in (x.get("message") or {})]
        except web.RequestException as e:
            log.warning("Telegram: %s", why(e))
            return ""
        except (ValueError, KeyError, TypeError, AttributeError):
            log.warning("Telegram: the bot's messages can't be read: "
                        "error=%d", r.status_code)
            return ""
        if not found:
            log.warning("Telegram: there is no chat to send to: send the bot "
                        "a message, or put the chat's number in the address")
            return ""
        _owners[token] = int(found[0])
    return str(_owners[token])


def _at(meta: Dict[str, Any]) -> Optional[str]:
    """(detect=no: oldforms.py, where none of its chats can be one)"""
    return "" if meta["netloc"] and (
        _places(meta) or meta["qsd"].get("detect") != "no") else None


def _too_large(label: str) -> str:
    """The line under a text whose picture its service wouldn't take."""
    log.warning("%s: %s (%s)", label, services.NO_PICTURE,
                services.cause("large"))
    return "\n" + i18n.t("srv.cmp.no_image")


@sending.sender("tgram", at=_at)
def telegram(body: str, title: str, notify_type: Any, attach: Any,
             meta: Dict[str, Any]) -> bool:
    """title and body are HTML (component._telegram_prepare). A text too
    long for a picture's comes after the picture, as a message of its own."""
    path = sending.picture(attach)
    size = os.path.getsize(path) if path else 0
    if size > FILE_MAX:
        path, body = None, body + html.escape(_too_large("Telegram"), False)
    text = re.sub(r"\r*\n[\r\n]+", "\r\n",
                  f"<b>{title}</b>\r\n{body}" if title else body)
    q = meta["qsd"]
    silent = q.get("silent") == "yes"
    places = _places(meta) or [x for x in [_owner(meta["netloc"])] if x]
    sent = arrived.current()
    done = sent.done if sent else set()
    if sent and len(places) > 1:
        sent.record.apart = True

    def ask(what: str, **kw: Any) -> bool:
        return _post("Telegram", f"{TELEGRAM}{meta['netloc']}/{what}",
                     failed=lambda x: x.get("ok") is False, **kw)
    def to_one(place: str) -> bool:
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
            if silent:
                data["disable_notification"] = True
            if short:
                data.update(caption=text, parse_mode="HTML",
                            show_caption_above_media=q.get(
                                "content") == "before")
            with open(path, "rb") as f:
                there = ask(what, data=data, files={
                    field: (os.path.basename(path), f)})
            if not there:
                if sent:
                    sent.record.picture_missed = True
                return False
            if not short:
                # (not again when only the text fails)
                done.add(("picture", place))
        else:
            short = False
        if not (short or ask("sendMessage", json=dict(
                to, text=text, parse_mode="HTML",
                disable_notification=silent,
                disable_web_page_preview=q.get("preview") != "yes"))):
            return False
        done.add(("text", place))
        if sent:
            sent.record.arrived = True
        return True
    missed = sent.record.missed if sent and len(places) > 1 else {}
    for place in places:
        if ("text", place) in done or place in missed:
            continue
        with sending.recipient():
            to_one(place)
        if sent and len(places) > 1 and arrived.unsure_too_often(sent, place):
            missed[place] = "timed out"
    left = [x for x in places if ("text", x) not in done]
    if sent and left and set(left) <= set(missed):
        sent.record.failures = ["never"]
    return bool(places) and not left


def _number(text: str) -> Union[int, str]:
    """A chat's or topic's number; a channel's name has an @. (@12345 is a
    number too: no channel's name starts with a digit)"""
    text = text.lstrip("@")
    return int(text) if re.fullmatch(r"-?\d+", text) else "@" + text


# ---- Pushover --------------------------------------------------------------

PUSHOVER = "https://api.pushover.net/1/messages.json"
# (by the first letter: in an address written by hand in moonraker.conf)
PUSHOVER_NAMES = {"l": "-2", "m": "-1", "n": "0", "h": "1", "e": "2"}
PICTURE_MAX = 5242880


def _pushover_failed(got: Dict[str, Any]) -> bool:
    return str(got.get("status")) == "0" or bool(got.get("errors"))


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
    if path and not 0 < os.path.getsize(path) <= PICTURE_MAX:
        path = None
        data["message"] = body + _too_large("Pushover")
    # (the token is in the form too: that is the one its API documents)
    auth = (meta["host"], "")
    if path is None:
        return _post("Pushover", PUSHOVER, failed=_pushover_failed, auth=auth,
                     data=data)
    with open(path, "rb") as f:
        return _post("Pushover", PUSHOVER, failed=_pushover_failed, auth=auth,
                     data=data, files={
                         "attachment": (os.path.basename(path), f)})


# ---- Gotify ----------------------------------------------------------------

# (by the first letter; a number is brought down to one of these)
GOTIFY_LEVELS = {"l": 0, "m": 3, "n": 5, "h": 8, "e": 10}


def _gotify_at(meta: Dict[str, Any]) -> Optional[str]:
    return sending.its_host(meta) if meta["fullpath"].strip("/") else None


@sending.sender("gotify", "gotifys", at=_gotify_at, stay=True)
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
        **sending.tls(meta),
        headers={"X-Gotify-Key": token}, json=said)
