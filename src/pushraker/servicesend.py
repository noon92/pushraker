# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Sends to Slack, Matrix, Signal, Home Assistant, Bark, MQTT and SMS, as each
one's own documentation says: one sender, psvc:// (services.py has the
address).

What a service answers never reaches the log with an address or a token
in it: only the kind of a failure is logged.

This file may be distributed under the terms of the GNU GPLv3 license."""

from __future__ import annotations

import datetime
import hashlib
import html
import itertools
import json
import logging
import os
import re
import ssl
import threading
import time
import unicodedata
import uuid
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple
from urllib.parse import quote, urlsplit

from . import answers, arrived, i18n, mqtt, sending, services, web
from .sending import why
from .services import (CAUSES, LABELS, NO_PICTURE, SCHEMA,
                       _slack_escape, matrix_room, people, slack_channel)

TIMEOUT = (10., 60.)      # connect, read: same as the component
log = logging.getLogger(sending.LOG)
# This thread's address says that no certificate is checked (sending.tls)
_unchecked = threading.local()


class Fail(Exception):
    """A send refused. cause: a name in CAUSES, or "" with the HTTP
    status (code). again: it may work later as it is."""

    def __init__(self, cause: str = "", code: int = 0, said: str = "",
                 again: Optional[bool] = None) -> None:
        super().__init__(cause or str(code))
        self.cause, self.code, self.said = cause, code, said
        self.again = again if again is not None else (
            cause in ("busy", "odd", "page")
            or not cause and code in (0, 408, 425)
            or code >= 500)


def _tidy(said: Any) -> str:
    """A service's own words for the log: short, and no phone number."""
    text = re.sub(r"\s+", " ", str(said or "")).strip()[:200]
    return re.sub(r"\+\d{6,15}", "<number>", text)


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
    names: Dict[str, str] = {}      # SMS: its provider's field names


def _call(method: str, url: str, headers: Optional[Dict[str, str]] = None,
          **kw: Any) -> web.Response:
    """A request. Never sent on to another address: that would hand the
    token to it (or turn a POST into a GET)."""
    with answers.limited():
        r = web.request(
            method, url, headers=dict({"User-Agent": "pushraker"},
                                      **(headers or {})),
            timeout=TIMEOUT, allow_redirects=False,
            **getattr(_unchecked, "tls", {}), **kw)
    if 300 <= r.status_code < 400:
        raise Fail("moved")
    if r.status_code == 429:
        raise Fail("busy", 429)
    if r.status_code == 413:
        raise Fail("large", 413)
    return r


def _json(r: web.Response) -> Any:
    try:
        return r.json()
    except ValueError:
        return None


def _data(r: web.Response) -> Dict[str, Any]:
    got = _json(r)
    return got if isinstance(got, dict) else {}


def _good(r: web.Response) -> bool:
    return 200 <= r.status_code < 300


def _answer(r: web.Response) -> Dict[str, Any]:
    """A good answer's JSON ({}: it has none, or stopped partway). Not a web
    page: the address is wrong, or a hotspot's page answers for every
    address."""
    if answers.is_page(r):
        raise Fail("page")
    return _data(r)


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
        r = _call("POST", f"{job.at}/api/{method}", _bearer(job),
                  harmless=method == "files.getUploadURLExternal", **kw)
        if not _good(r):
            raise Fail(code=r.status_code)
        got = _answer(r)
        if got.get("ok") is False:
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
    if not slot.get("upload_url") or not slot.get("file_id"):
        raise Fail("odd", again=False)      # (the text goes without it)
    with open(job.picture, "rb") as f:
        r = _call("POST", str(slot["upload_url"]),
                  {"Content-Type": "application/octet-stream"}, data=f,
                  harmless=True)
    if not _good(r):
        raise Fail(code=r.status_code)
    _answer(r)
    done = {"files": [{"id": slot.get("file_id"), "title": job.title[:200]}],
            "initial_comment": text}
    # (a person has no channel until something was sent to them)
    done["channels" if channel[0] in "UW" else "channel_id"] = channel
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
        r = _call(method, f"{job.at}/_matrix/{path}", headers,
                  harmless=True, **kw)      # (a message has its own ID)
        got = _answer(r) if _good(r) else _data(r)
        code = str(got.get("errcode") or "")
        if _good(r) and not code:
            return got
        cause = {"M_UNKNOWN_TOKEN": "expired", "M_MISSING_TOKEN": "token",
                 "M_NOT_FOUND": "channel", "M_FORBIDDEN": "invite",
                 "M_INVALID_PARAM": "channel" if "/join/" in path else "",
                 "M_LIMIT_EXCEEDED": "busy", "M_TOO_LARGE": "large"}.get(
                     code, "token" if r.status_code == 401 else
                     "odd" if _good(r) or not code and r.status_code < 500
                     else "")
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

    def put(name: str, content: Dict[str, Any]) -> None:
        # (its ID the same at every attempt: a room takes it once, also
        # when it was the answer that got lost)
        sent = arrived.current()
        ident_ = sent.ident(f"{room} {name}") if sent else uuid.uuid4().hex
        if thread:
            content["m.relates_to"] = {
                "rel_type": "m.thread", "event_id": thread,
                "is_falling_back": True,
                "m.in_reply_to": {"event_id": thread}}
        try:
            ask("PUT", f"client/v3/rooms/{quote(ident, safe='')}/send/"
                f"m.room.message/{ident_}", json=content)
        except Fail:
            _rooms.pop(known, None)     # (left, or removed from it)
            raise
    title = " ".join(job.title.split())
    rich = "<br>".join(x for x in (
        f"<b>{html.escape(title, quote=False)}</b>" if title else "",
        job.body.replace("\n", "<br>")) if x)
    put("text", {
        # An app gives a notice no sound: the quiet priorities
        "msgtype": "m.notice" if job.prio in ("min", "low") else "m.text",
        "body": "\n".join(x for x in (title, plain(job.body)) if x),
        "format": "org.matrix.custom.html", "formatted_body": rich})
    if address and job.picture:
        name = os.path.basename(job.picture)
        try:
            put("picture", {"msgtype": "m.image", "body": name,
                            "url": address,
                            "info": {"mimetype": _mime(job.picture),
                                     "size": os.path.getsize(job.picture)}})
        except (Fail, web.RequestException) as e:
            # The text is there: not all of it again for the picture
            log.warning("Matrix: %s (%s)", NO_PICTURE, e.said if isinstance(
                e, Fail) else why(e))


def plain(text: str) -> str:
    """The text of Matrix's HTML, for an app that shows none."""
    text = re.sub(r'<a href="([^"]*)">(.*?)</a>', r"\2: \1", text)
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def _signal(job: Job) -> None:
    """signal-cli-rest-api: POST /v2/send. (One person or group a call:
    _apart.)"""
    msg: Dict[str, Any] = {
        "number": job.who, "recipients": people(job.to),
        "message": "\n".join(x for x in (job.title, job.body) if x)}
    if job.picture:
        with open(job.picture, "rb") as f:
            msg["base64_attachments"] = [web.Base64(f)]
            r = _call("POST", f"{job.at}/v2/send", json=msg)
    else:
        r = _call("POST", f"{job.at}/v2/send", json=msg)
    if _good(r) and not _answer(r).get("error"):
        return
    said = str(_data(r).get("error") or "")
    low = said.lower()
    if "unregistered" in low or "invalid group" in low:
        raise Fail("recipient", r.status_code, said)
    if "not registered" in low or "account does not exist" in low or \
            "no such account" in low:
        raise Fail("number" if job.who in said or "account" in low
                   else "recipient", r.status_code, said)
    if _good(r) or not said and r.status_code < 500:
        raise Fail("odd", r.status_code, said, again=False)
    raise Fail(code=r.status_code, said=said)


# Home Assistant keeps what is uploaded: a few names, used in turn
HA_PICTURES = 10
HA_PANEL = "persistent_notification"
# (from the clock, and with a name of the printer's own: another Pushraker on
# the same Home Assistant, or this one started again, would put its picture
# in place of one that a phone is about to fetch)
_ha_turn = itertools.count(int(time.time()))


def _ha_name(job: Job, ext: str) -> str:
    # (the same after a restart: never more than ten for a printer)
    whose = hashlib.sha256(job.group.encode("utf-8", "replace")).hexdigest()
    return f"pushraker_{whose[:6]}_{next(_ha_turn) % HA_PICTURES}{ext}"


# What the two phone systems call the priorities (Home Assistant, Bark):
# passive has no sound, time-sensitive gets through a Focus that lets it
LEVELS = {"min": "passive", "low": "passive", "default": "active",
          "high": "time-sensitive", "max": "time-sensitive"}


def _ha_action(to: str) -> str:
    return to[len("notify."):] if to.startswith("notify.") else to


def _homeassistant(job: Job) -> None:
    """The notify action by Home Assistant's REST API; the picture goes to
    its media folder first (needs an administrator's token). Its own
    Notifications panel (HA_PANEL) shows text and links, no buttons and no
    pictures."""
    action = _ha_action(job.to)
    inside = action == HA_PANEL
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
        name = _ha_name(job, ext)
        with open(job.picture, "rb") as f:
            r = _call("POST", f"{job.at}/api/media_source/local_source/"
                      "upload", _bearer(job), data={
                          "media_content_id":
                          "media-source://media_source/local/."},
                      files={"file": (name, f, _mime(job.picture))},
                      harmless=True)
        if not _good(r):
            # (not an administrator's, no media folder: the text only)
            raise Fail(code=r.status_code, again=r.status_code >= 500
                       and r.status_code != 500)
        data["image"] = f"/media/local/{name}"
    said = {"title": job.title, "message": job.body, "data": data}
    if inside:
        del said["data"]
        if job.buttons:
            said["message"] += "\n\n" + " · ".join(
                f"[{t}]({u})" for t, u in job.buttons[:3])
    r = _call("POST", f"{job.at}/api/services/notify/{action}", _bearer(job),
              json=said)
    if _good(r):
        _answer(r)
        return
    raise Fail({401: "token", 400: "action", 404: "address"}.get(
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
    got = _answer(r) if _good(r) else _data(r)
    code = got.get("code")
    if _good(r) and not (isinstance(code, int) and code >= 400):
        return
    said = str(got.get("message") or "")
    if "device" in said.lower() and r.status_code in (200, 400):
        raise Fail("device", 400, said)
    if not got and r.status_code < 500:
        raise Fail("odd", r.status_code, again=False)
    raise Fail(code=int(got.get("code") or r.status_code), said=said)


# Every message has all of these, so that whatever reads it never looks for
# one that isn't there (docs/destinations.md, MQTT)
MQTT_FIELDS = ("event", "printer", "title", "message", "priority", "time",
               "state", "file", "progress", "layer", "layers", "eta",
               "reason", "code", "picture")


def _mqtt(job: Job) -> None:
    """The notification as JSON (component._mqtt_text; Send Test's is its
    text), and its picture before it, on a topic of its own."""
    more = ""
    try:
        got, end = json.JSONDecoder().raw_decode(job.body)
        more = job.body[end:]
    except ValueError:
        got = None
    if not isinstance(got, dict):
        got = {"event": "test", "title": job.title, "message": job.body}
    elif more.strip():
        # (sent again without its picture: a line that says so, put after)
        got["message"] = str(got.get("message") or "") + more
    shot = mqtt.picture(job.picture)
    got.update(printer=job.group, priority=job.prio,
               picture=f"{job.to}/picture" if shot else None)
    if not got.get("time"):
        got["time"] = datetime.datetime.now().astimezone().isoformat(
            timespec="seconds")
    text = json.dumps({k: got.get(k) for k in MQTT_FIELDS},
                      ensure_ascii=False).encode("utf-8")
    try:
        mqtt.send(job.at, job.who, job.key,
                  ([(f"{job.to}/picture", shot)] if shot else [])
                  + [(job.to, text)], **getattr(_unchecked, "tls", {}))
    except mqtt.Refused as e:
        raise Fail(e.why, again=e.why == "busy")
    except ssl.SSLCertVerificationError as e:
        why_ = services.cert_cause(e, "certificate")
        if not why_:
            raise           # ("SSL error")
        raise Fail(why_, again=why_ != "certificate")
    except OSError:
        if shot and len(shot) > mqtt.PACKET_USUAL:
            # (perhaps too large for it: Mosquitto hangs up then. The text
            # at once; if it can't be reached at all, that says so)
            raise Fail("large", again=False) from None
        raise


# What an SMS holds 160 of (GSM 7-bit, 3GPP TS 23.038); those after it take
# the room of two
_GSM = frozenset("@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789"
                 ":;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿"
                 "abcdefghijklmnopqrstuvwxyzäöñüà")
_GSM_TWO = frozenset("^{}\\[~]|€")
# One of these alone would leave room for 70 characters in place of 160
_GSM_AS = {"…": "...", "–": "-", "—": "-", "‘": "'", "’": "'", "“": '"',
           "”": '"', "·": "-", "•": "-", "→": "->", "×": "x", "°": "",
           "\u00a0": " ", "\u202f": " "}


def _latin(text: str) -> bool:
    return all(c in _GSM or c in _GSM_TWO for c in text)


def _sms_count(text: str) -> int:
    """How many SMSs a text takes: 160 Latin characters fit in one, or 153 in
    each of several; 70 and 67 of any others. A character that takes the room
    of two isn't split between two of them."""
    latin = _latin(text)
    wide = [2 if (c in _GSM_TWO if latin else c > "\uffff") else 1 for c in text]
    if sum(wide) <= (160 if latin else 70):
        return 1
    each, count, used = 153 if latin else 67, 1, 0
    for w in wide:
        if used + w > each:
            count, used = count + 1, 0
        used += w
    return count


def _sms_fit(text: str, parts: int) -> str:
    """The text without its emoji, cut to so many SMSs."""
    text = "".join(c for c in text if c not in "\ufe0e\ufe0f\u200d\u20e3"
                   and not (c >= "\u2190" and unicodedata.category(c)
                            in ("So", "Sk")))
    text = re.sub(r"[ \t]+", " ", re.sub(r"(?m)^[ \t]+", "", text)).strip()
    plain = "".join(_GSM_AS.get(c, c) for c in text)
    if _latin(plain):
        text = plain

    def fits(x: str) -> bool:
        return _sms_count(x) <= parts
    if fits(text):
        return text
    # (the start of a Russian text can be all Latin: each length is measured)
    low, high = 0, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        if fits(text[:mid].rstrip() + "..."):
            low = mid
        else:
            high = mid - 1
    return text[:low].rstrip() + "..."


def _sms_login(name: Dict[str, str], key: str
               ) -> Tuple[Dict[str, str], Dict[str, Any]]:
    """(headers, fields) that every request to an SMS provider has: the key,
    and the fields of its own it asks for."""
    data = services.sms_extra(name.get("extra") or "",
                              name.get("format") != "form") or {}
    if name["key"].lower() == "authorization":
        return {"Authorization": key}, data
    return {}, dict(data, **{name["key"]: key})


def _sms_said(r: web.Response, name: Dict[str, str], key: str,
              *who: str) -> str:
    """What the provider answered, without what is private in it: the key (its
    last word too, without "Bearer"), the provider's own fields (a password
    can be one), and the numbers, with + or without. Longest first."""
    said = r.content[:2000].decode("utf-8", "replace").replace("\\/", "/")
    extra = services.sms_extra(name.get("extra") or "", False) or {}
    private = {key, key.split(" ")[-1]} | {
        str(x) for x in extra.values() if len(str(x)) >= 5
        and str(x).lower() != "false"}
    for x in who:
        private |= {x, x.lstrip("+")}
    for x in sorted((x for x in private if x), key=len, reverse=True):
        said = said.replace(x, "***")
    return said


_SMS_PAGE = re.compile(rb"<(?:!doctype\s+html|html|head|body)\b", re.I)


def _begins_as_page(text: bytes) -> bool:
    """Whether an answer begins as a web page does, after an XML line and
    comments (taken off one by one: a pattern for all of them can take
    forever)."""
    text = text[:2000].lstrip(b"\xef\xbb\xbf \t\r\n")
    for start, end in [(b"<?xml", b">")] + [(b"<!--", b"-->")] * 20:
        if text.startswith(start):
            text = text.partition(end)[2].lstrip()
    return bool(_SMS_PAGE.match(text))


def _sms_refused(r: web.Response) -> bool:
    """A 2xx whose own words say that nothing was sent: "success": false
    ("ok" with some), or a list of messages with an error in each. Only what
    can't mean anything else: a message sent and taken for a failure would be
    sent, and paid for, again."""
    try:
        got = json.loads(r.content[:20000].decode("utf-8-sig"))
    except (ValueError, RecursionError):
        return False
    if isinstance(got, list) and len(got) == 1:
        got = got[0]
    if not isinstance(got, dict):
        return False
    said = {str(k).lower(): v for k, v in got.items()}
    if any(said.get(k) is False or str(said.get(k)).lower() == "false"
           for k in ("success", "ok")):
        return True
    each = said.get("messages")
    return isinstance(each, list) and bool(each) and all(
        isinstance(m, dict) and bool(m.get("error-text")) for m in each)


def _sms_body(name: Dict[str, str], data: Dict[str, Any]) -> Dict[str, Any]:
    return {"data" if name.get("format") == "form" else "json": data}


def _sms(job: Job) -> None:
    """The key, the sender, the recipient and the text, under the names its
    provider has for them. There is no standard for what one answers: a 2xx
    is a message sent unless it says that it isn't (_sms_refused), and what
    it answered is logged as it is."""
    name = job.names
    headers, data = _sms_login(name, job.key)
    data[name["to"]] = job.to
    data[name["text"]] = _sms_fit(
        job.title + "\n" + job.body, int(name.get("parts") or 2))
    if job.who:
        data[name["who"]] = job.who
    r = _call("POST", job.at, headers, **_sms_body(name, data))
    said = _sms_said(r, name, job.key, job.to, job.who)
    if r.status_code in (500, 502, 504) or r.status_code >= 520:
        # (a server that failed at it, or a gateway that lost its server:
        # the message may have gone out. Like one without an answer, it isn't
        # sent, and paid for, again and again for ten minutes)
        arrived.no_answer()
        raise Fail(code=r.status_code, said=said)
    if not _good(r):
        raise Fail(code=r.status_code, said=said)
    if _begins_as_page(r.content):
        # (a login page or a wrong address. Only what begins as a page does:
        # many a simple provider answers "OK<br>" and calls it HTML)
        arrived.no_answer()
        raise Fail("page", said=said)
    if _sms_refused(r):
        raise Fail("sms_refused", code=r.status_code, said=said, again=True)
    log.info("%s%d %s", services.SMS_SAID, r.status_code, _tidy(said))


def sms_balance(d: Dict[str, Any]) -> str:
    """What the provider's balance address answers, as it is. Some take the
    key as they do for a message, others only answer a GET: the second is
    asked where the first isn't known (404, 405), or where the key goes in a
    header. OSError: no answer."""
    name = dict({of: d[f] for f, of in services.SMS_NAMES},
                format=d["service_format"], extra=d["service_extra"])
    headers, data = _sms_login(name, d["secret"])
    at = d["service_balance"]
    _unchecked.tls = {"verify": False} if services.unchecked(d) else {}
    try:
        r = None if headers else _call("POST", at, headers,
                                       harmless=True, **_sms_body(name, data))
        if r is None or r.status_code in (404, 405):
            r = _call("GET", at, headers, harmless=True, params={
                k: json.dumps(v) if isinstance(v, bool) else str(v)
                for k, v in data.items()})
    except Fail as e:
        return str(e.code) if e.code else i18n.t(CAUSES[e.cause])
    finally:
        _unchecked.tls = {}
    return f"{r.status_code} {_tidy(_sms_said(r, name, d['secret']))}".strip()


SENDERS: Dict[str, Callable[[Job], None]] = {
    "slack": _slack, "matrix": _matrix, "signal": _signal,
    "homeassistant": _homeassistant, "bark": _bark, "mqtt": _mqtt,
    "sms": _sms}


def deliver(job: Job) -> None:
    """Sent, or Fail. A picture the service won't have (no permission for
    files, too large) never holds the text up: that goes at once."""
    send_it = SENDERS[job.kind]
    if job.picture and job.kind in ("bark", "sms"):
        job = job._replace(picture=None)
    if job.picture and job.kind == "homeassistant" \
            and _ha_action(job.to) == HA_PANEL:
        # (and Notification history says that no picture went)
        log.info("%s: %s", LABELS[job.kind], NO_PICTURE)
        job = job._replace(picture=None)
    if job.picture:
        try:
            send_it(job)
            return
        except Fail as e:
            if e.again:
                raise
            no = e
        job = job._replace(picture=None, body=job.body + "\n"
                           + i18n.t("srv.cmp.no_image"))
        send_it(job)
        log.warning("%s: %s (%s)", LABELS[job.kind], NO_PICTURE,
                    _tidy(no.said) or no.cause or f"HTTP {no.code}")
        return
    send_it(job)


# A failure that is the same for every recipient: the others aren't asked
SAME_FOR_ALL = ("number", "moved", "odd", "page", "busy")


def _apart(job: Job) -> None:
    """A message to several people or groups, each their own: signal-cli
    sends nothing to anybody when one of them is unknown to Signal. Who has
    it isn't sent it again at the next attempt, nor is one who can never
    get it."""
    sent = arrived.current()
    done = sent.done if sent else set()
    record = sent.record if sent else arrived.Record()
    record.apart = True
    asked = sent.asked if sent else {}
    fails: List[Exception] = []
    given_up = False
    # (one that had no answer last time comes last: it can take a minute)
    for who in sorted(people(job.to), key=lambda x: asked.get(x, 0)):
        if ("to", who) in done or who in record.missed:
            continue
        asked[who] = asked.get(who, 0) + 1
        try:
            with sending.recipient():
                deliver(job._replace(to=who))
        except Fail as e:
            fails.append(e)
            if record.unsure:
                # (an SMS that may have gone out all the same)
                if not arrived.unsure_too_often(sent, who):
                    break
                record.missed[who] = i18n.t(
                    CAUSES[e.cause], i18n.ENGLISH) if e.cause else str(e.code)
                given_up = True
                continue
            if e.cause in SAME_FOR_ALL or not e.cause and e.code >= 500:
                break
            if not e.again:
                record.missed[who] = i18n.t(
                    CAUSES[e.cause], i18n.ENGLISH) if e.cause else str(e.code)
        except web.RequestException as e:
            fails.append(e)
            if not arrived.unsure_too_often(sent, who):
                break
            record.missed[who] = "timed out"
            given_up = True
        else:
            done.add(("to", who))
            record.arrived = True
    if given_up and not [x for x in people(job.to) if ("to", x)
                              not in done and x not in record.missed]:
        record.failures = ["never"]
    # What another attempt may put right first; else why it can't be
    for e in sorted(fails, key=lambda e: isinstance(e, Fail) and not e.again):
        raise e
    if record.missed and not record.arrived:
        raise Fail("recipient")


def _at(meta: Dict[str, Any]) -> Optional[str]:
    kind = meta["fullpath"].strip("/")
    if kind not in SENDERS:
        return None
    # (Slack and Bark have servers of their own)
    return "" if meta["qsd"].get("at") == services.PUBLIC.get(kind) \
        else urlsplit(meta["qsd"].get("at") or "").hostname


@sending.sender(SCHEMA, at=_at)
def send(body: str, title: str, notify_type: Any, attach: Any,
         meta: Dict[str, Any]) -> bool:
    q = meta["qsd"]
    kind = meta["fullpath"].strip("/")
    label = LABELS.get(kind, kind)
    try:
        buttons = [[str(x) for x in b[:2]] for b in
                   json.loads(q.get("btn") or "[]") if len(b) >= 2]
    except (ValueError, TypeError):
        buttons = []
    try:
        names = {str(k): str(v) for k, v in
                 json.loads(q.get("names") or "{}").items()}
    except (ValueError, AttributeError):
        names = {}
    prio = q.get("prio") or "default"
    job = Job(kind, q.get("at") or "", q.get("key") or "", q.get("to") or "",
              q.get("who") or "", q.get("mention") or "",
              prio if prio in LEVELS else "default",
              q.get("group") or "", buttons, title or "", body or "",
              sending.picture(attach), names)
    _unchecked.tls = sending.tls(meta)
    try:
        if kind in ("signal", "sms") and len(people(job.to)) > 1:
            _apart(job)
        else:
            deliver(job)
        return True
    except web.RequestException as e:
        log.warning("%s: %s", label, why(e))
    except OSError as e:
        # (MQTT: a connection of its own)
        log.warning("%s: %s", label, why(e))
    except Fail as e:
        said = _tidy(e.said)
        if said and kind == "sms":
            log.info("%s%d %s", services.SMS_SAID, e.code, said)
        elif said:
            log.info("%s answered: %s", label, said)
        if e.cause:
            log.warning("%s: %s", label,
                        i18n.t(CAUSES[e.cause], i18n.ENGLISH))
        else:
            # (short_cause reads the number)
            log.warning("%s: error=%d", label, e.code)
    finally:
        _unchecked.tls = {}
    return False
