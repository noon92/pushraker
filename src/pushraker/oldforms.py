# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Addresses written by hand in moonraker.conf (a [pushraker] section that
carries the notifications itself), in the forms Apprise has for the services
Pushraker sends to: the versions up to 0.5.0b3 took any of them.

  line("render, ntfys://ntfy.sh/a/b")   # "render, pntfy://...\\nrender, ..."

Each becomes the address, or the addresses, that sending.py's senders take.
What isn't one of these forms stays as it is. Only loaded for such a
section."""

from __future__ import annotations

import re
from typing import Any, Dict, List
from urllib.parse import quote, unquote

from . import sending

_HOOK = re.compile(r"https://discord(?:app)?\.com/api/webhooks/(\d+)/([\w-]+)"
                   r"/?(?:\?(.*))?", re.I)
_NTFY = re.compile(r"https?://ntfy\.sh(/[^?]*)?(\?.*)?", re.I)
_CHAT = re.compile(r"(@?-?\d{1,32}|@?[a-z_-][a-z0-9_-]+)(:\d+)?", re.I)
_MAIL = re.compile(r"[^\s,;<>\"]+@[^\s,;<>\"]+")
_NEXT = re.compile(r"[\s,]+(?=[a-z][a-z0-9]*://)", re.I)
_LIST = re.compile(r"[\s,;]+")
PRIORITIES = {"1": "min", "2": "low", "3": "default", "4": "high",
              "5": "max"}


def line(value: str) -> str:
    """An option's lines, "<image>, <address>" each."""
    out: List[str] = []
    for x in value.split("\n"):
        image, comma, url = x.partition(",")
        # (several on a line, as it always could be)
        out += [f"{image}, {u}" for one in _NEXT.split(url.strip())
                for u in ours(one)] if comma else [x]
    return "\n".join(out)


def ours(url: str) -> List[str]:
    m = _HOOK.fullmatch(url)
    if m:
        url = f"discord://{m.group(1)}/{m.group(2)}?{m.group(3) or ''}"
    m = _NTFY.fullmatch(url)
    if m:
        url = f"ntfys://ntfy.sh{m.group(1) or ''}{m.group(2) or ''}"
    meta = sending.read(url)
    if meta is None:
        return [url]
    kind = meta["kind"]
    make = _MAKE.get(kind) or _MAKE.get(kind[:-1] if kind[-1:] == "s" else "")
    try:
        return make(meta, url) if make else [url]
    except (KeyError, IndexError, ValueError):
        return [url]


def _url(kind: str, netloc: str, path: str, q: Dict[str, Any]) -> str:
    text = "&".join(f"{quote(k, safe=':+-')}={quote(str(v), safe='')}"
                    for k, v in q.items() if v or k[:1] in ":+-")
    return f"{kind}://{netloc}/{path}" + (f"?{text}" if text else "")


def _parts(meta: Dict[str, Any]) -> List[str]:
    """Who it goes to: the path's parts, and to=."""
    return [x for part in meta["fullpath"].split("/") + [
        meta["qsd"].get("to", "")] for x in _LIST.split(part) if x]


def _place(meta: Dict[str, Any]) -> str:
    return meta["host"] + (f":{meta['port']}" if meta["port"] else "")


def _ntfy(meta: Dict[str, Any], url: str) -> List[str]:
    q, topics, at = meta["qsd"], _parts(meta), _place(meta)
    secure = "yes" if meta["kind"] == "ntfys" else "no"
    if q.get("mode") == "cloud" or not meta["fullpath"].strip("/") and not (
            meta["user"] or "." in meta["host"] or meta["port"]
            or q.get("mode") == "private"):
        # ntfy://<topic>: at its public server
        if "." not in meta["host"]:
            topics.insert(0, meta["host"])
        at, secure = "ntfy.sh", "yes"
    if not topics:
        return [url]
    word = meta["password"]
    token = q.get("token") or ((word or meta["user"]) if (
        q.get("auth") == "token" or not (word and meta["user"]) and
        (word or meta["user"]).startswith("tk_")) else "")
    level = q.get("priority", "").lower()
    # (by its first letters, as it always could be)
    level = PRIORITIES.get(level) or next((
        name for start, name in (("mi", "min"), ("l", "low"), ("d", "default"),
                                 ("n", "default"), ("mod", "default"),
                                 ("h", "high"), ("ma", "max"), ("e", "max"),
                                 ("u", "max")) if level.startswith(start)), "")
    login = {"token": token} if token else {"user": meta["user"],
                                            "pass": word}
    return [_url("pntfy", at, quote(t, safe=""), dict(
        login, secure=secure, priority=level,
        tags=q.get("xtags") or q.get("tags"),
        **{k: q.get(k) for k in ("actions", "click", "attach", "delay",
                                 "email", "verify")})) for t in topics]


def _discord(meta: Dict[str, Any], url: str) -> List[str]:
    q = meta["qsd"]
    # (<@123>, <@&123>, @everyone: discord.mention's words for them)
    ping = re.fullmatch(r"<?@?(&?)!?(\w+)>?", q.get("ping", ""))
    if ping:
        q = dict(q, ping=("role:" if ping.group(1) else "") + ping.group(2))
    return [_url("discord", meta["host"], meta["fullpath"].strip("/"), {
        "name": meta["user"], "ping": q.get("ping"),
        "thread": q.get("thread") or q.get("thread_id")})]


def _telegram(meta: Dict[str, Any], url: str) -> List[str]:
    """A channel is written with or without its @. Without any chat it is
    the bot's owner (pushsend._owner), but not for one that can't be one."""
    q = meta["qsd"]
    topic = q.get("topic") or q.get("thread") or ""
    bot = re.sub(r"^bot(?=\d)", "", unquote(meta["netloc"]), flags=re.I)
    who = [x if ":" in x or not topic else f"{x}:{topic}"
           for x in _parts(meta) if _CHAT.fullmatch(x)]
    return [_url("tgram", bot, "/".join(quote(x, safe="@-:") for x in who), {
        "silent": q.get("silent"), "preview": q.get("preview"),
        "content": q.get("content") or "before",
        "detect": "" if who or not _parts(meta) else "no"})]


def _pushover(meta: Dict[str, Any], url: str) -> List[str]:
    q, token = meta["qsd"], meta["host"]
    q = dict({k: q.get(k) for k in (
        "priority", "sound", "url", "url_title", "expire", "interval")},
        html="1" if q.get("format") == "html" else "")
    to = _parts(meta)
    devices = [x for x in to if x[0] != "#"]
    out = [f"{quote(meta['user'], safe='')}@{token}"] \
        if devices or not to else []
    return [_url("pover", at, ",".join(devices), q) for at in out] + [
        _url("pover", f"{quote(x[1:], safe='')}@{token}", "", q)
        for x in to if x[0] == "#"]


def _mail(meta: Dict[str, Any], url: str) -> List[str]:
    q, host = meta["qsd"], meta["host"]
    user = meta["user"] or q.get("user", "")
    word = meta["password"] or q.get("pass", "")
    sender = q.get("from", "")
    name = q.get("name") or ("" if sender else sending.NAME)
    if user and "@" not in (sender or "@"):
        # (a name alone)
        name, sender = q.get("name") or sender, ""
    if user and not sender:
        # (its own address, which another server's name doesn't change)
        sender = user if "@" in user else f"{user}@{host}"
    kind, mode = meta["kind"], q.get("mode", "").lower()
    if mode == "insecure":
        kind, mode = "mailto", ""
    elif mode:
        kind = "mailtos"
    # Those who get a copy get an email of their own
    to = _MAIL.findall(" ".join(
        [q.get(k, "") for k in ("to", "cc", "bcc")]
        + meta["fullpath"].split("/")))
    if not to and (q.get("to") or meta["fullpath"].strip("/")):
        return [url]        # (nobody it can go to: not to oneself then)
    login = f"{quote(user, safe='')}:{quote(word, safe='')}@" if user else ""
    return [_url(kind, login + (q.get("smtp") or host) + (
        f":{meta['port']}" if meta["port"] else ""), "", dict(
            {k: v for k, v in q.items() if k[:1] == "+"},
            to=",".join(to), name=name, mode=mode, inline=q.get("inline"),
            reply=q.get("reply"), verify=q.get("verify"), **{"from": sender}))]


def _slack(meta: Dict[str, Any], url: str) -> List[str]:
    """A bot's token. (An incoming webhook's three can't send pictures, and
    Pushraker has no sender for it)"""
    token = meta["host"]
    if not token.lower().startswith("xox"):
        return [url]
    return [_service("slack", "https://slack.com", meta, key=token,
                     to=x.lstrip("#+@") if re.fullmatch(
                         r"[#+@]?[CDGU][A-Z0-9]{8,}", x) else x)
            for x in _parts(meta)]


def _matrix(meta: Dict[str, Any], url: str) -> List[str]:
    """With an access token. (Pushraker doesn't log in with a password)"""
    token = meta["qsd"].get("token") or (
        "" if meta["user"] and meta["password"] else
        meta["user"] or meta["password"])
    return [_service("matrix", _web(meta), meta, key=token, to=x)
            for x in _parts(meta)] if token else [url]


def _number(x: str) -> str:
    """A phone number as Signal has it; anything else (a group) as it is."""
    return "+" + re.sub(r"\D", "", x) if re.fullmatch(
        r"\+?[\d().-]{7,}", x) else x


def _signal(meta: Dict[str, Any], url: str) -> List[str]:
    who, *to = [_number(x) for x in _parts(meta)]
    # (none: a message to oneself)
    return [_service("signal", _login(meta), meta, who=who, to=",".join(to or [who]))]


def _home(meta: Dict[str, Any], url: str) -> List[str]:
    """Home Assistant's own Notifications panel."""
    *path, token = _parts(meta)
    at = _web(dict(meta, port=meta["port"] or (
        8123 if meta["kind"] == "hassio" else None)))
    return [_service("homeassistant", "/".join([at] + path), meta,
                     key=token, to="notify.persistent_notification")]


def _bark(meta: Dict[str, Any], url: str) -> List[str]:
    q = meta["qsd"]
    level = {"p": "low", "a": "default", "t": "high", "c": "max"}.get(
        (q.get("level") or " ")[0].lower(), "default")
    return [_service("bark", _login(meta), meta, key=x, prio=level,
                     group=q.get("group")) for x in _parts(meta)]


def _mqtt(meta: Dict[str, Any], url: str) -> List[str]:
    secure = meta["kind"] == "mqtts"
    at = f"{meta['kind']}://{meta['host']}:" \
        f"{meta['port'] or (8883 if secure else 1883)}"
    return [_service("mqtt", at, meta, key=meta["password"], who=meta["user"],
                     to=x)
            for x in [meta["fullpath"].strip("/")] + _LIST.split(
                meta["qsd"].get("to", "")) if x]


def _web(meta: Dict[str, Any]) -> str:
    return sending.server(meta, meta["kind"][-1:] == "s")


def _login(meta: Dict[str, Any]) -> str:
    """...with the login of a server that asks for one (web.py sends it)."""
    if not meta["user"]:
        return _web(meta)
    return _web(meta).replace("://", "://" + quote(
        meta["user"], safe="") + ":" + quote(meta["password"], safe="") + "@", 1)


def _service(kind: str, at: str, meta: Dict[str, Any], **q: Any) -> str:
    q = dict({"at": at, "prio": "default",
              "verify": meta["qsd"].get("verify")}, **q)
    return _url("psvc", at.partition("://")[2].partition("/")[0].rpartition("@")[2],
                kind, q)


_MAKE = {"ntfy": _ntfy, "discord": _discord, "tgram": _telegram, "pover": _pushover,
         "mailto": _mail, "slack": _slack, "matrix": _matrix,
         "signal": _signal, "hassio": _home, "bark": _bark, "mqtt": _mqtt}
