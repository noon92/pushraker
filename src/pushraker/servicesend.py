# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Sends to Slack, Matrix, Signal, Mattermost, Rocket.Chat, Home
Assistant, Bark and Pushbullet, as each one's own documentation says: one
Apprise sender, psvc:// (services.py has the address, and why these aren't
sent by Apprise's own services).

What a service answers never reaches the log with an address or a token
in it: requests puts both in its exceptions, so only the kind of failure
is logged.

This file may be distributed under the terms of the GNU GPLv3 license."""

from __future__ import annotations

import base64
import html
import itertools
import json
import logging
import os
import re
import uuid
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple
from urllib.parse import quote, unquote

import requests

from . import answers, compat, i18n
from .services import (CAUSES, LABELS, NO_PICTURE, RX_MM_LINK,
                       RX_ROCKET_LINK, SCHEMA, _md_escape, _slack_escape,
                       matrix_room, people, slack_channel)

TIMEOUT = (10., 60.)      # connect, read: same as the component
log = logging.getLogger("apprise")


class Fail(Exception):
    """A send refused. cause: a name in CAUSES, or "" with the HTTP
    status (code). again: it may work later as it is."""

    def __init__(self, cause: str = "", code: int = 0, said: str = "",
                 again: Optional[bool] = None) -> None:
        super().__init__(cause or str(code))
        self.cause, self.code, self.said = cause, code, said
        self.again = again if again is not None else (
            cause in ("busy", "odd") or not cause and code in (0, 408, 425)
            or code >= 500)


def _tidy(said: Any) -> str:
    """A service's own words for the log: short, and no phone number."""
    text = re.sub(r"\s+", " ", str(said or "")).strip()[:200]
    return re.sub(r"\+\d{6,15}", "<number>", text)


def _why(e: Exception) -> str:
    """A request that failed, in the words component.short_cause knows
    (requests puts the address, and so a token, in the exception's)."""
    low = str(e).lower()
    if isinstance(e, requests.Timeout):
        return "timed out"
    if isinstance(e, requests.exceptions.SSLError):
        return "SSL error"
    if "refused" in low:
        return "connection refused"
    if "resolve" in low or "getaddrinfo" in low or "not known" in low:
        return "failed to resolve"
    if isinstance(e, requests.ConnectionError):
        return "could not connect"
    return type(e).__name__


# ---- sending --------------------------------------------------------------

class Job(NamedTuple):
    """One message to one destination."""
    kind: str
    at: str                 # the server's address, no / at its end
    key: str                # the token
    to: str
    who: str
    mention: str
    prio: str
    group: str
    buttons: List[List[str]]
    title: str
    body: str
    picture: Optional[str]  # its file


def _call(method: str, url: str, headers: Optional[Dict[str, str]] = None,
          **kw: Any) -> requests.Response:
    """A request. Never sent on to another address: that would hand the
    token to it (or turn a POST into a GET)."""
    with answers.limited():
        r = requests.request(
            method, url, headers=dict({"User-Agent": "pushraker"},
                                      **(headers or {})),
            timeout=TIMEOUT, allow_redirects=False, **kw)
    if 300 <= r.status_code < 400:
        raise Fail("moved")
    if r.status_code == 429:
        raise Fail("busy", 429)
    if r.status_code == 413:
        raise Fail("large", 413)
    return r


def _data(r: requests.Response) -> Dict[str, Any]:
    try:
        got = r.json()
    except ValueError:
        got = None
    return got if isinstance(got, dict) else {}


def _answer(r: requests.Response) -> Dict[str, Any]:
    """A good answer's JSON. Something that isn't JSON came from another
    program: the address is wrong."""
    got = _data(r)
    if not got:
        raise Fail("odd", again=False)
    return got


def _bearer(job: Job) -> Dict[str, str]:
    return {"Authorization": f"Bearer {job.key}"}


def _mime(path: str) -> str:
    return "image/png" if path.lower().endswith(".png") else "image/jpeg"


def _headed(job: Job, bold: str) -> str:
    """The title in bold over the text, and the mention before them."""
    title = " ".join(job.title.split())
    if title:
        title = f"{bold}{title}{bold}" if bold[0] not in title else title
    return "\n".join(x for x in (
        " ".join(x for x in (_mention(job), title) if x), job.body) if x)


def _mention(job: Job) -> str:
    """Who is mentioned: on high and max only, as on Discord."""
    m = job.mention
    if not m or job.prio not in ("high", "max"):
        return ""
    if job.kind != "slack":
        return "@" + m
    if m in ("here", "channel", "everyone"):
        return f"<!{m}>"
    return f"<!subteam^{m}>" if m.startswith("S") else f"<@{m}>"


SLACK_CAUSES = {
    "token": ("invalid_auth", "not_authed", "token_revoked", "token_expired",
              "account_inactive", "not_allowed_token_type"),
    "channel": ("channel_not_found", "invalid_channel", "is_archived"),
    "join": ("not_in_channel", "no_permission", "access_denied",
             "posting_to_channel_denied"),
    "scope": ("missing_scope",),
    "busy": ("ratelimited", "rate_limited", "internal_error", "fatal_error",
             "service_unavailable", "request_timeout")}


def _slack(job: Job) -> None:
    """https://docs.slack.dev: chat.postMessage; a picture in three steps
    (files.getUploadURLExternal, the upload, files.completeUploadExternal,
    whose initial_comment is the text)."""
    def ask(method: str, **kw: Any) -> Dict[str, Any]:
        r = _call("POST", f"{job.at}/api/{method}", _bearer(job), **kw)
        if r.status_code != 200:
            raise Fail(code=r.status_code)
        got = _answer(r)
        if not got.get("ok"):
            error = str(got.get("error") or "")
            raise Fail(next((c for c, all_ in SLACK_CAUSES.items()
                             if error in all_), ""), 400, error)
        return got
    channel, thread = slack_channel(job.to)
    # (the title is Pushraker's words, not yet escaped as the text is)
    text = _headed(job._replace(title=_slack_escape(job.title)), "*")
    if not job.picture:
        msg = {"channel": channel, "text": text, "unfurl_links": False,
               "unfurl_media": False}
        if thread:
            msg["thread_ts"] = thread
        ask("chat.postMessage", json=msg)
        return
    name = os.path.basename(job.picture)
    slot = ask("files.getUploadURLExternal", data={
        "filename": name, "length": str(os.path.getsize(job.picture))})
    with open(job.picture, "rb") as f:
        r = _call("POST", str(slot.get("upload_url") or ""),
                  {"Content-Type": "application/octet-stream"}, data=f)
    if r.status_code != 200:
        raise Fail(code=r.status_code)
    done = {"files": [{"id": slot.get("file_id"), "title": job.title[:200]}],
            "channel_id": channel, "initial_comment": text}
    if thread:
        done["thread_ts"] = thread
    ask("files.completeUploadExternal", json=done)


# (server, token, name typed) -> the room's own ID
_rooms: Dict[Tuple[str, str, str], str] = {}


def _matrix(job: Job) -> None:
    """https://spec.matrix.org/latest/client-server-api/. Two events when
    there's a picture (not every app shows a picture's caption): it is
    uploaded first, so that a server refusing it refuses the message."""
    def ask(method: str, path: str, **kw: Any) -> Dict[str, Any]:
        headers = dict(_bearer(job), **kw.pop("headers", {}))
        r = _call(method, f"{job.at}/_matrix/{path}", headers, **kw)
        if r.status_code == 200:
            return _answer(r)
        got = _data(r)
        code = str(got.get("errcode") or "")
        cause = {"M_UNKNOWN_TOKEN": "token", "M_MISSING_TOKEN": "token",
                 "M_NOT_FOUND": "channel", "M_FORBIDDEN": "invite",
                 "M_INVALID_PARAM": "channel" if "/join/" in path else "",
                 "M_LIMIT_EXCEEDED": "busy", "M_TOO_LARGE": "large"}.get(
                     code, "token" if r.status_code == 401 else
                     "odd" if not code and r.status_code < 500 else "")
        raise Fail(cause, r.status_code, str(got.get("error") or ""),
                   again=False if cause == "odd" else None)
    room, thread = matrix_room(job.to)
    known = (job.at, job.key, room)
    ident = _rooms.get(known, "")
    if not ident:
        # (accepts an invitation, finds a name's room, and does nothing
        # in a room the account is in)
        ident = str(ask("POST", f"client/v3/join/{quote(room, safe='')}",
                        json={}).get("room_id") or "")
        if not ident:
            raise Fail("odd")
        _rooms[known] = ident
    address = ""
    if job.picture:
        with open(job.picture, "rb") as f:
            address = str(ask(
                "POST", "media/v3/upload", data=f,
                params={"filename": os.path.basename(job.picture)},
                headers={"Content-Type": _mime(job.picture)}
            ).get("content_uri") or "")
        if not address:
            raise Fail("odd")

    def put(content: Dict[str, Any]) -> None:
        if thread:
            content["m.relates_to"] = {
                "rel_type": "m.thread", "event_id": thread,
                "is_falling_back": True,
                "m.in_reply_to": {"event_id": thread}}
        try:
            ask("PUT", f"client/v3/rooms/{quote(ident, safe='')}/send/"
                f"m.room.message/{uuid.uuid4().hex}", json=content)
        except Fail:
            _rooms.pop(known, None)     # (left, or removed from it)
            raise
    title = " ".join(job.title.split())
    rich = "<br>".join(x for x in (
        f"<b>{html.escape(title, quote=False)}</b>" if title else "",
        job.body.replace("\n", "<br>")) if x)
    put({
        # An app gives a notice no sound: the quiet priorities
        "msgtype": "m.notice" if job.prio in ("min", "low") else "m.text",
        "body": "\n".join(x for x in (title, plain(job.body)) if x),
        "format": "org.matrix.custom.html", "formatted_body": rich})
    if address and job.picture:
        name = os.path.basename(job.picture)
        try:
            put({"msgtype": "m.image", "body": name, "url": address,
                 "info": {"mimetype": _mime(job.picture),
                          "size": os.path.getsize(job.picture)}})
        except (Fail, requests.RequestException) as e:
            # The text is there: not all of it again for the picture
            log.warning("Matrix: %s (%s)", NO_PICTURE, e.said if isinstance(
                e, Fail) else _why(e))


def plain(text: str) -> str:
    """The text of Matrix's HTML, for an app that shows none."""
    text = re.sub(r'<a href="([^"]*)">(.*?)</a>', r"\2: \1", text)
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def _signal(job: Job) -> None:
    """signal-cli-rest-api: POST /v2/send."""
    msg: Dict[str, Any] = {
        "number": job.who, "recipients": people(job.to),
        "message": "\n".join(x for x in (job.title, job.body) if x)}
    if job.picture:
        with open(job.picture, "rb") as f:
            msg["base64_attachments"] = [
                base64.b64encode(f.read()).decode("ascii")]
    r = _call("POST", f"{job.at}/v2/send", json=msg)
    if r.status_code in (200, 201):
        return
    said = str(_data(r).get("error") or "")
    low = said.lower()
    if "unregistered" in low or "invalid group" in low:
        raise Fail("recipient", r.status_code, said)
    if "not registered" in low or "account does not exist" in low or \
            "no such account" in low:
        raise Fail("number" if job.who in said or "account" in low
                   else "recipient", r.status_code, said)
    if not said and r.status_code < 500:
        raise Fail("odd", r.status_code, again=False)
    raise Fail(code=r.status_code, said=said)


def _mattermost(job: Job) -> None:
    """https://docs.mattermost.com/api: POST /files, then /posts."""
    def ask(method: str, path: str, **kw: Any) -> Dict[str, Any]:
        r = _call(method, f"{job.at}/api/v4/{path}", _bearer(job), **kw)
        if r.status_code in (200, 201):
            return _answer(r)
        got = _data(r)
        cause = {401: "token", 403: "join", 404: "channel"}.get(
            r.status_code, "")
        if not got and r.status_code < 500:
            cause = "odd"       # (not Mattermost's answer)
        raise Fail(cause, r.status_code, str(got.get("message") or ""),
                   again=False if cause == "odd" else None)
    channel, root = job.to, ""
    m = RX_MM_LINK.fullmatch(job.to)
    if m:
        first = ask("GET", f"posts/{m.group(1)}")
        channel = str(first.get("channel_id") or "")
        root = str(first.get("root_id") or "") or m.group(1)
    post: Dict[str, Any] = {"channel_id": channel,
                            "message": _headed(job._replace(
                                title=_md_escape(job.title)), "**")}
    if root:
        post["root_id"] = root
    if job.picture:
        with open(job.picture, "rb") as f:
            got = ask("POST", "files", data={"channel_id": channel}, files={
                "files": (os.path.basename(job.picture), f,
                          _mime(job.picture))})
        post["file_ids"] = [str(x["id"]) for x in got.get("file_infos") or []
                            if isinstance(x, dict) and x.get("id")]
    mark = {"high": "important", "max": "urgent"}.get(job.prio)
    if mark and not root:
        # Its own mark for a message (not on an answer in a thread, and
        # not on every server)
        try:
            ask("POST", "posts", json=dict(post, metadata={
                "priority": {"priority": mark}}))
            return
        except Fail as e:
            if e.code not in (400, 403, 501):
                raise
    ask("POST", "posts", json=post)


def _rocketchat(job: Job) -> None:
    """https://docs.rocket.chat/apidocs: chat.postMessage; a picture by
    rooms.media and rooms.mediaConfirm, on an older server rooms.upload."""
    headers = {"X-Auth-Token": job.key, "X-User-Id": job.who}

    def ask(method: str, path: str, **kw: Any) -> Dict[str, Any]:
        r = _call(method, f"{job.at}/api/v1/{path}", headers, **kw)
        got = _data(r)
        if r.status_code == 200 and got.get("success"):
            return got
        said = str(got.get("errorType") or got.get("error") or "")
        low = said.lower()
        cause = "token" if r.status_code == 401 else \
            "channel" if "room-not-found" in low or "invalid-channel" in low \
            or "invalid-room" in low or "invalid-user" in low else \
            "join" if "not-allowed" in low or "not-in-room" in low \
            or r.status_code == 403 else \
            "large" if "too-large" in low else \
            "odd" if not got and r.status_code not in (404, 405) \
            and r.status_code < 500 else ""
        raise Fail(cause, r.status_code, str(got.get("error") or said),
                   again=False if cause == "odd" else None)
    to, thread = job.to, ""
    m = RX_ROCKET_LINK.fullmatch(to)
    if m:
        to, thread = "#" + unquote(m.group(1)), m.group(2)
    known = (job.at, job.key, to)
    room = _rooms.get(known, "")
    if not room:
        got = ask("POST", "im.create", json={"username": to[1:]}) \
            if to.startswith("@") else ask(
                "GET", "rooms.info", params={"roomName": to[1:]}
                if to.startswith("#") else {"roomId": to})
        room = str((got.get("room") or {}).get("_id") or "")
        if not room:
            raise Fail("channel", 400)
        _rooms[known] = room
    try:
        _rocket_post(job, ask, room, thread)
    except Fail:
        # (deleted, and perhaps made again under its name: asked for anew
        # next time)
        _rooms.pop(known, None)
        raise


def _rocket_post(job: Job, ask: Callable[..., Dict[str, Any]], room: str,
                 thread: str) -> None:
    msg = {"tmid": thread} if thread else {}
    text = _headed(job, "*")
    if not job.picture:
        ask("POST", "chat.postMessage", json=dict(msg, roomId=room,
                                                  text=text))
        return
    name = os.path.basename(job.picture)
    try:
        with open(job.picture, "rb") as f:
            got = ask("POST", f"rooms.media/{room}",
                      files={"file": (name, f, _mime(job.picture))})
    except Fail as e:
        if e.code not in (404, 405):
            raise
        with open(job.picture, "rb") as f:
            ask("POST", f"rooms.upload/{room}", data=dict(msg, msg=text),
                files={"file": (name, f, _mime(job.picture))})
        return
    ident = str((got.get("file") or {}).get("_id") or "")
    if not ident:
        raise Fail("odd")
    ask("POST", f"rooms.mediaConfirm/{room}/{ident}", json=dict(msg,
                                                                msg=text))


# Home Assistant keeps what is uploaded: a few names, used in turn
HA_PICTURES = 10
_ha_turn = itertools.count()
# What the two phone systems call the priorities (Home Assistant, Bark):
# passive has no sound, time-sensitive gets through a Focus that lets it
LEVELS = {"min": "passive", "low": "passive", "default": "active",
          "high": "time-sensitive", "max": "time-sensitive"}


def _homeassistant(job: Job) -> None:
    """The notify action by Home Assistant's REST API; the picture goes to
    its media folder first (needs an administrator's token)."""
    data: Dict[str, Any] = {
        # Android: a notification channel each (Android keeps a channel's
        # importance as it was first made)
        "channel": f"Pushraker {job.prio}", "importance": job.prio,
        "group": job.group,
        "push": {"interruption-level": LEVELS[job.prio]}}
    if job.prio in ("high", "max"):
        data.update(ttl=0, priority="high")
    if job.buttons:
        data["actions"] = [{"action": "URI", "title": t, "uri": u}
                           for t, u in job.buttons[:3]]
    if job.picture:
        ext = ".png" if job.picture.lower().endswith(".png") else ".jpg"
        name = f"pushraker_{next(_ha_turn) % HA_PICTURES}{ext}"
        with open(job.picture, "rb") as f:
            r = _call("POST", f"{job.at}/api/media_source/local_source/"
                      "upload", _bearer(job), data={
                          "media_content_id":
                          "media-source://media_source/local/."},
                      files={"file": (name, f, _mime(job.picture))})
        if r.status_code != 200:
            # (not an administrator's, no media folder: the text only)
            raise Fail(code=r.status_code, again=r.status_code >= 500
                       and r.status_code != 500)
        data["image"] = f"/media/local/{name}"
    action = job.to[len("notify."):] if job.to.startswith("notify.") \
        else job.to
    r = _call("POST", f"{job.at}/api/services/notify/{action}", _bearer(job),
              json={"title": job.title, "message": job.body, "data": data})
    if r.status_code in (200, 201):
        try:
            r.json()
        except ValueError:
            raise Fail("odd", again=False)
        return
    raise Fail({401: "token", 400: "action", 404: "action"}.get(
        r.status_code, ""), r.status_code, str(_data(r).get("message") or ""))


def _bark(job: Job) -> None:
    """bark-server: POST /push. It takes a picture only as a public
    address, which a printer's picture has none of."""
    msg: Dict[str, Any] = {
        "device_key": job.key, "title": job.title, "body": job.body,
        "group": job.group,
        "level": LEVELS[job.prio].replace("time-s", "timeS")}
    if job.buttons:
        msg["url"] = job.buttons[0][1]
    r = _call("POST", f"{job.at}/push", json=msg)
    got = _data(r)
    if r.status_code == 200 and got.get("code") == 200:
        return
    said = str(got.get("message") or "")
    if "device" in said.lower() and r.status_code in (200, 400):
        raise Fail("device", 400, said)
    if not got and r.status_code < 500:
        raise Fail("odd", r.status_code, again=False)
    raise Fail(code=int(got.get("code") or r.status_code), said=said)


def _pushbullet(job: Job) -> None:
    """https://docs.pushbullet.com: a note; with a picture, a file whose
    text holds the title too (a file has none)."""
    def ask(path: str, msg: Dict[str, Any]) -> Dict[str, Any]:
        r = _call("POST", f"{job.at}/v2/{path}",
                  {"Access-Token": job.key}, json=msg)
        if r.status_code == 200:
            return _answer(r)
        error = _data(r).get("error")
        error = error if isinstance(error, dict) else {}
        said = str(error.get("message") or "")
        raise Fail("quota" if "pro" in str(error.get("code") or "").split("_")
                   else "token" if r.status_code in (401, 403) else "",
                   r.status_code, said)
    if not job.picture:
        ask("pushes", {"type": "note", "title": job.title, "body": job.body})
        return
    name = os.path.basename(job.picture)
    slot = ask("upload-request", {"file_name": name,
                                  "file_type": _mime(job.picture)})
    with open(job.picture, "rb") as f:
        r = _call("POST", str(slot.get("upload_url") or ""), files={
            "file": (name, f, _mime(job.picture))})
    if r.status_code not in (200, 201, 204):
        raise Fail(code=r.status_code)
    ask("pushes", {"type": "file", "file_name": slot.get("file_name") or name,
                   "file_type": slot.get("file_type") or _mime(job.picture),
                   "file_url": slot.get("file_url"),
                   "body": "\n".join(x for x in (job.title, job.body) if x)})


SENDERS: Dict[str, Callable[[Job], None]] = {
    "slack": _slack, "matrix": _matrix, "signal": _signal,
    "mattermost": _mattermost, "rocketchat": _rocketchat,
    "homeassistant": _homeassistant, "bark": _bark,
    "pushbullet": _pushbullet}


def _picture(attach: Any) -> Optional[str]:
    for a in attach or []:
        path = a.path if hasattr(a, "path") else str(a)
        if path and os.path.exists(path):
            return str(path)
    return None


def deliver(job: Job) -> None:
    """Sent, or Fail. A picture the service won't have (no permission for
    files, too large) never holds the text up: that goes at once."""
    send_it = SENDERS[job.kind]
    if job.picture and job.kind == "bark":
        job = job._replace(picture=None)
    if job.picture:
        try:
            send_it(job)
            return
        except Fail as e:
            if e.again:
                raise
            why = e
        job = job._replace(picture=None, body=job.body + "\n"
                           + i18n.t("srv.cmp.no_image"))
        send_it(job)
        log.warning("%s: %s (%s)", LABELS[job.kind], NO_PICTURE,
                    _tidy(why.said) or why.cause or f"HTTP {why.code}")
        return
    send_it(job)


@compat.sender(SCHEMA, "Pushraker")
def send(body: str, title: str, notify_type: Any, attach: Any,
         meta: Dict[str, Any], *args: Any, **kwargs: Any) -> bool:
    q = meta.get("qsd") or {}
    kind = (meta.get("fullpath") or "").strip("/")
    label = LABELS.get(kind, kind)
    try:
        buttons = [[str(x) for x in b[:2]] for b in
                   json.loads(q.get("btn") or "[]") if len(b) >= 2]
    except (ValueError, TypeError):
        buttons = []
    prio = q.get("prio") or "default"
    job = Job(kind, q.get("at") or "", q.get("key") or "", q.get("to") or "",
              q.get("who") or "", q.get("mention") or "",
              prio if prio in LEVELS else "default",
              q.get("group") or "", buttons, title or "", body or "",
              _picture(attach))
    try:
        deliver(job)
        return True
    except requests.RequestException as e:
        log.warning("%s: %s", label, _why(e))
    except Fail as e:
        said = _tidy(e.said)
        if said:
            log.info("%s answered: %s", label, said)
        if e.cause:
            log.warning("%s: %s", label,
                        i18n.t(CAUSES[e.cause], i18n.ENGLISH))
        else:
            # (short_cause reads the number)
            log.warning("%s: error=%d", label, e.code)
    return False
