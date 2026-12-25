# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Progress message that updates itself ("One message that updates
itself", progress_update): sent once with post(), then changed with edit().
Discord (a channel's webhook, a bot's direct message) and Telegram only.

The other notifications go through Apprise, which doesn't say what id a
message got; these are sent here, one request at a time, never retried
here (component.py: the next update is the retry). Blocking: in a thread.

What the services say (Dec 2026):
- Discord: PATCH .../messages/<id>, by the webhook or bot that sent it. No
  time limit; edits of a message over an hour old have a limit of their own,
  not published (error 30046). "attachments" lists the files the message
  keeps, so a text-only edit names the picture that is there.
- Telegram: editMessageText, editMessageCaption, editMessageMedia. The 48
  hours in its docs are for messages the bot didn't send. A chat takes one
  message a second, a group 20 a minute.
- Neither notifies anyone of an edit.

Nothing logged or returned holds an address: they have the token in them."""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import urllib.parse
from typing import Any, Dict, NamedTuple, Optional, Tuple

import requests

from . import answers, discord, settings

TIMEOUT = (10., 40.)        # connect, read
SCHEMES = ("tgram", "discordwh", "discorddm")
CAPTION_MAX = 1024          # Telegram: the text of a message with a picture
# Discord's error codes: opcodes-and-status-codes
UNKNOWN_MESSAGE = 10008
OLD_EDITS = 30046
TELEGRAM_GONE = ("message to edit not found", "message can't be edited",
                 "message_id_invalid")


class Address(NamedTuple):
    """A destination's address, taken apart."""
    kind: str
    token: str              # Discord webhook: <id>/<token>
    to: str                 # Telegram's chat, the Discord user
    topic: str
    qsd: Dict[str, str]


class Result(NamedTuple):
    ok: bool = False
    id: str = ""            # the message's
    file: str = ""          # Discord: its picture's id
    pictured: bool = False  # the picture given is in it now
    gone: bool = False      # the message was deleted
    refused: bool = False   # the token or the chat: no use asking again
    cause: str = ""
    wait: float = 0.        # seconds the service asks to wait


def address(url: str) -> Optional[Address]:
    kind, _, rest = str(url or "").partition("://")
    if kind not in SCHEMES:
        return None
    rest, _, query = rest.partition("?")
    qsd = dict(urllib.parse.parse_qsl(query))
    if kind == "discordwh":
        return Address(kind, rest.strip("/"), "", "", qsd)
    if kind == "discorddm":
        token, _, user = rest.rpartition("@")
        return Address(kind, token, user.strip("/"), "", qsd)
    token, _, chat = rest.partition("/")
    chat, _, topic = urllib.parse.unquote(chat.strip("/")).partition(":")
    return Address(kind, token, chat, topic, qsd)


def key(a: Address) -> str:
    """Which place a message is in, for the file on disk: another token,
    chat or topic is another place. Nothing can be read from it."""
    return hashlib.sha256("\n".join(a[:4]).encode()).hexdigest()[:16]


def visible(text: str) -> int:
    """A Telegram text's length as it counts it: without its tags."""
    return len(html.unescape(re.sub(r"<[^>]+>", "", text)).encode(
        "utf-16-le")) // 2


def _request(method: str, url: str, token: str, **kw: Any
             ) -> Tuple[Optional[requests.Response], str]:
    headers = {"User-Agent": discord.USER_AGENT}
    if token:
        headers["Authorization"] = f"Bot {token}"
    try:
        with answers.limited():
            return requests.request(method, url, headers=headers,
                                    timeout=TIMEOUT, **kw), ""
    except requests.RequestException as e:
        return None, discord._why(e)


def _json(r: requests.Response) -> Dict[str, Any]:
    try:
        data = r.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _seconds(value: Any) -> float:
    try:
        return max(0., float(value or 0.))
    except (TypeError, ValueError):
        return 0.


def _picture(path: Optional[str]) -> Tuple[str, str]:
    """(name, type) a picture is sent under."""
    ext = os.path.splitext(path or "")[1].lower()
    return ("image.png", "image/png") if ext == ".png" \
        else ("image.jpg", "image/jpeg")


# ---- Discord ---------------------------------------------------------------

def _discord_place(a: Address) -> Tuple[str, str, Result]:
    """(the address its messages are under, the bot's token, why not)."""
    if a.kind == "discordwh":
        return f"{discord.API}/webhooks/{a.token}", "", Result()
    channel = discord._dm_channels.get((a.token, a.to))
    if channel is None:
        r, why = _request("POST", f"{discord.API}/users/@me/channels",
                          a.token, json={"recipient_id": a.to})
        if r is None:
            return "", "", Result(cause=why)
        channel = str(_json(r).get("id") or "") if r.status_code == 200 \
            else ""
        if not channel:
            return "", "", _discord_failed(r)
        discord._dm_channels[(a.token, a.to)] = channel
    return f"{discord.API}/channels/{channel}/messages", a.token, Result()


def _discord_failed(r: requests.Response) -> Result:
    data = _json(r)
    code = int(_seconds(data.get("code")))
    cause = f"HTTP {r.status_code}, {data.get('message') or 'error'}"
    if r.status_code == 429 or code == OLD_EDITS:
        return Result(cause=cause, wait=_seconds(
            data.get("retry_after") or r.headers.get("Retry-After")))
    if code == UNKNOWN_MESSAGE:
        return Result(cause=cause, gone=True)
    return Result(cause=cause, refused=r.status_code in (401, 403, 404))


def _discord(a: Address, title: str, body: str, kind: str,
             card: Optional[Dict[str, Any]], path: Optional[str],
             name: str, message: str, file: str) -> Result:
    place, bot, bad = _discord_place(a)
    if not place:
        return bad
    payload = discord._payload(
        body, title, kind, a.qsd, "" if message
        else discord.mention(a.qsd.get("ping", "")), card)
    embed = payload["embeds"][0]
    if message:
        # (an edit can't change these)
        payload.pop("flags", None)
    elif a.qsd.get("name") and a.kind == "discordwh":
        payload["username"] = a.qsd["name"][:80]
    fname, mime = (_picture(path) if path else (name, ""))
    if path:
        embed["image"] = {"url": f"attachment://{fname}"}
        # (the only one listed: an earlier picture goes)
        payload["attachments"] = [{"id": 0, "filename": fname}]
    elif file:
        embed["image"] = {"url": f"attachment://{fname}"}
        payload["attachments"] = [{"id": file}]
    if a.kind == "discordwh":
        url = f"{place}/messages/{message}" if message \
            else f"{place}?wait=true"
    else:
        url = f"{place}/{message}" if message else place
    method = "PATCH" if message else "POST"
    if path:
        with open(path, "rb") as f:
            r, why = _request(method, url, bot,
                              data={"payload_json": json.dumps(payload)},
                              files={"files[0]": (fname, f, mime)})
    else:
        r, why = _request(method, url, bot, json=payload)
    if r is None:
        return Result(cause=why)
    if r.status_code != 200:
        return _discord_failed(r)
    data = _json(r)
    files = [x for x in data.get("attachments") or [] if isinstance(x, dict)]
    return Result(True, str(data.get("id") or message),
                  str(files[0].get("id") or "") if files else file,
                  bool(path))


# ---- Telegram --------------------------------------------------------------

def _telegram(a: Address, text: str, path: Optional[str], pictured: bool,
              message: str) -> Result:
    data: Dict[str, Any] = {"chat_id": a.to}
    if message:
        data["message_id"] = message
    else:
        if a.topic:
            data["message_thread_id"] = a.topic
        if a.qsd.get("silent") == "yes":
            data["disable_notification"] = "true"
    name, mime = _picture(path)
    if path and message:
        what = "editMessageMedia"
        data["media"] = json.dumps({
            "type": "photo", "media": "attach://picture", "caption": text,
            "parse_mode": "HTML"})
    elif path or pictured:
        what = "editMessageCaption" if message else "sendPhoto"
        data.update(caption=text, parse_mode="HTML")
    else:
        what = "editMessageText" if message else "sendMessage"
        data.update(text=text, parse_mode="HTML", link_preview_options=(
            json.dumps({"is_disabled": True})))
    url = f"{settings.TELEGRAM_API}{a.token}/{what}"
    if path:
        with open(path, "rb") as f:
            r, why = _request("POST", url, "", data=data, files={
                "picture" if message else "photo": (name, f, mime)})
    else:
        r, why = _request("POST", url, "", data=data)
    if r is None:
        return Result(cause=why)
    got = _json(r)
    if r.status_code == 200 and got.get("ok"):
        sent = got.get("result")
        return Result(True, str(sent.get("message_id") or message)
                      if isinstance(sent, dict) else message, "", bool(path))
    said = str(got.get("description") or "error")
    if "message is not modified" in said.lower():
        return Result(True, message, "", bool(path))
    cause = f"HTTP {r.status_code}, {said}"
    if r.status_code == 429:
        return Result(cause=cause, wait=_seconds(
            (got.get("parameters") or {}).get("retry_after")))
    if message and any(x in said.lower() for x in TELEGRAM_GONE):
        return Result(cause=cause, gone=True)
    return Result(cause=cause, refused=r.status_code in (401, 403, 404)
                  or "chat not found" in said.lower())


# ---- either ----------------------------------------------------------------

def send(a: Address, title: str, body: str, kind: str = "info",
         card: Optional[Dict[str, Any]] = None, path: Optional[str] = None,
         message: str = "", file: str = "", name: str = "image.jpg",
         pictured: bool = False) -> Result:
    """The message sent, or (`message`: its id) changed. title and body
    ready for the service (component._prepare). path: a new picture;
    without one a changed message keeps the picture it has (pictured;
    Discord: file and name). A picture the service won't take: the text
    all the same."""
    def once(p: Optional[str]) -> Result:
        try:
            if a.kind == "tgram":
                return _telegram(a, f"<b>{title}</b>\n{body}", p, pictured,
                                 message)
            return _discord(a, title, body, kind, card, p, name, message,
                            file)
        except OSError as e:
            # (the picture's file)
            return Result(cause=type(e).__name__)
    got = once(path)
    if path and not (got.ok or got.gone or got.refused or got.wait) and (
            got.cause.startswith(("HTTP 400", "HTTP 413"))
            or not os.path.isfile(path)):
        got = once(None)
    return got
