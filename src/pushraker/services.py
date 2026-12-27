# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Slack, Matrix, Signal, Home Assistant, Bark and MQTT, and any other service
by its Apprise address.

This file has their settings, addresses and texts; servicesend.py sends.
(It is imported with settings.py, before Apprise is: nothing here may load
Apprise at import.)

The five are sent by Pushraker, not by Apprise's own services of those
names: Apprise 1.2.0 (the Creality Hi's) sends Slack pictures in a way
Slack has switched off, has neither threads nor links for most of them,
and says little about why a send failed. They are one Apprise sender (as
ntfy.py and discord.py are), so the queues, retries and pictures are the
same as everywhere:

  psvc://<server[:port]>/<type>?at=<server's address>&key=<token>
      &to=<channel>&who=<account>&mention=<who>&prio=<priority>
      &group=<printer>&btn=<JSON [[title, address], ...]>

Every service has the same few settings (settings.DEST_DEFAULTS):
service_server, service_user, service_channel (each printer's),
service_mention, and the push secret. describe() is what the page draws
their form from.

A channel can be a link to a message, where the service has threads: the
notifications are then answers in that message's thread.

"Other (Apprise address)" is Apprise's own sending; check_address() says
why an address can't be used, without loading services it doesn't need.

This file may be distributed under the terms of the GNU GPLv3 license."""

from __future__ import annotations

import functools
import html
import json
import logging
import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import quote, unquote, urlparse

from . import addresses, applite, i18n, mqtt

SCHEMA = "psvc"
OTHER = "apprise"
log = logging.getLogger("apprise")

# In the order of the page's list
TYPES = ("slack", "matrix", "signal", "homeassistant", "bark", "mqtt")
LABELS = {"slack": "Slack", "matrix": "Matrix", "signal": "Signal",
          "homeassistant": "Home Assistant", "bark": "Bark",
          "mqtt": "MQTT", OTHER: "Apprise"}
# Those with a server of the user's own, and the ones that have a public
# one (used when the field is left empty)
SERVERS = ("matrix", "signal", "homeassistant", "bark", "mqtt")
PUBLIC = {"bark": "https://api.day.app", "slack": "https://slack.com"}
# Each printer's own channel, always needed
CHANNELS = ("slack", "matrix", "signal", "homeassistant", "mqtt")
USERS = ("signal",)             # an account beside the secret
MENTIONS = ("slack",)
SECRETS = tuple(t for t in TYPES if t != "signal") + (OTHER,)
# A broker at home often needs neither
OPEN = ("mqtt",)
# The links go in the text; the others have buttons (Home Assistant), one
# address to open (Bark), or are data (MQTT)
TEXT_LINKS = tuple(t for t in TYPES if t not in (
    "homeassistant", "bark", "mqtt")) + (OTHER,)
# Texts longer than this are cut: (counted in characters?, limit)
LIMITS = {
    "slack": (True, 3500),          # Slack advises 4000
    "matrix": (True, 12000),        # an event is 64 KB, the text in it twice
    "signal": (False, 2000),        # one message
    "homeassistant": (False, 2500),  # Apple's 4 KB for all of it
    "bark": (False, 2500),
    "mqtt": (True, 4000)}

RX_SECRET = {
    "slack": re.compile(r"xox[bp]-[A-Za-z0-9-]{10,250}"),
    "matrix": re.compile(r"[\x21-\x7e]{8,2000}"),
    "homeassistant": re.compile(r"[A-Za-z0-9_.-]{20,1000}"),
    "bark": re.compile(r"[A-Za-z0-9_-]{4,64}")}
RX_PHONE = re.compile(r"\+[0-9]{6,15}")
RX_USER = {"signal": RX_PHONE}
RX_LOGIN = re.compile(r"[^\x00-\x1f\x7f]{0,500}")
# (U and W: a person, who gets it as a direct message)
RX_SLACK_ID = re.compile(r"[CGDUW][A-Z0-9]{6,20}")
RX_SLACK_LINK = re.compile(
    r"https://[a-z0-9.-]+\.slack\.com/archives/([CGD][A-Z0-9]{6,20})/"
    r"p(\d{10})(\d{6})(?:\?(\S*))?", re.I)
# (a name can have anything but a colon in it. Without a server only a
# room's ID, of a room version 12)
RX_ROOM = re.compile(r"#[^:\x00-\x1f\x7f]+:\S+|![^\s\x00]+")
# Each part of it percent-encoded, or as it is
RX_ROOM_LINK = re.compile(
    r"https://(?:matrix\.to|app\.element\.io)/#/(?:room/)?"
    r"((?:[!#]|%21|%23)[^\s/?]+)(?:/((?:\$|%24)[^\s?]+?))?/?(?:\?\S*)?", re.I)
RX_SIGNAL_TO = re.compile(r"\+[0-9]{6,15}|group\.[A-Za-z0-9+/=_-]{8,200}|"
                          r"[A-Za-z_][A-Za-z0-9_]{2,31}\.[0-9]{2,9}|"
                          r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
RX_ACTION = re.compile(r"(?:notify\.)?[a-z0-9_]{1,120}")
MAX_TO = 5
RX_MENTION = {
    "slack": re.compile(r"|[UW][A-Z0-9]{6,20}|S[A-Z0-9]{6,20}|here|channel|"
                        r"everyone")}


# ---- why a send failed ----------------------------------------------------

# Each reason in English (logged, compared and kept in the history) and
# its text's key; {service} isn't in them: the line they are in names it
CAUSES = {
    "token": "srv.svc.why.token",
    "expired": "srv.svc.why.expired",
    "address": "srv.svc.why.address",
    "thread": "srv.svc.why.thread",
    "login": "srv.svc.why.login",
    "certificate": "srv.svc.why.certificate",
    "scope": "srv.svc.why.scope",
    "channel": "srv.svc.why.channel",
    "join": "srv.svc.why.join",
    "invite": "srv.svc.why.invite",
    "number": "srv.svc.why.number",
    "recipient": "srv.svc.why.recipient",
    "action": "srv.svc.why.action",
    "device": "srv.svc.why.device",
    "busy": "srv.svc.why.busy",
    "large": "srv.svc.why.large",
    "moved": "srv.svc.why.moved",
    "odd": "srv.svc.why.odd"}
# Those that waiting doesn't put right: not tried again
FINAL = frozenset(("token", "expired", "address", "thread", "login",
                   "certificate", "scope", "channel", "join", "invite",
                   "number", "recipient", "action", "device", "moved"))
NO_PICTURE = "sent without the picture"


@functools.lru_cache(maxsize=1)
def _english() -> Dict[str, str]:
    """{reason in English: its name}."""
    return {i18n.t(key, i18n.ENGLISH): name for name, key in CAUSES.items()}


def cause_of(messages: Sequence[str]) -> str:
    """The reason (in English) in what a send logged, or ""."""
    for text in reversed(list(messages)):
        for said in _english():
            if text.endswith(": " + said):
                return said
    return ""


def cause(name: str) -> str:
    """A reason as it is logged (cause_of finds it after a colon)."""
    return i18n.t(CAUSES[name], i18n.ENGLISH)


def no_picture(messages: Sequence[str]) -> bool:
    """A send that arrived without its picture (what it logged)."""
    return any(": " + NO_PICTURE in m for m in messages)


def cause_text(cause: str) -> str:
    """A reason in Pushraker's language ("": not one of these)."""
    name = _english().get(cause)
    return i18n.t(CAUSES[name]) if name else ""


def is_final(cause: str) -> bool:
    return _english().get(cause) in FINAL


# ---- the address, and the text in it --------------------------------------

def server_of(s: Dict[str, Any]) -> str:
    """Its server's address. Only the types with a server field have one
    of the user's: what is left in it from another type is never sent a
    token."""
    own = str(s.get("service_server") or "").rstrip("/") \
        if s["provider"] in SERVERS else ""
    if s["provider"] == "mqtt":
        # (as typed, 192.168.1.30, it is the same broker as stored)
        own = mqtt.address(own) or own
    return own or PUBLIC.get(s["provider"], "")


def ready(s: Dict[str, Any]) -> bool:
    """Everything a send needs is filled in."""
    t = s["provider"]
    return bool((t not in SECRETS or t in OPEN or s["secret"])
                and (t == OTHER or server_of(s))
                and (t not in CHANNELS or s["service_channel"])
                and (t not in USERS or s["service_user"]))


def row_url(s: Dict[str, Any], priority: str,
            items: Sequence[Tuple[str, str, str]]) -> str:
    """The address for one notification (settings.row_url)."""
    t = s["provider"]
    if t == OTHER:
        # Longer than the service takes: several messages, as Apprise
        # divides it, not refused
        url = str(s["secret"])
        if not re.search(r"[?&]overflow=", url):
            url += ("&" if "?" in url else "?") + "overflow=split"
        return url + ("&" if "?" in url else "?") + MARK
    at = server_of(s)
    q = {"at": at, "key": s["secret"], "to": s["service_channel"],
         "who": s["service_user"], "mention": s["service_mention"],
         "prio": priority, "group": s.get("name") or ""}
    if q["key"] != q["key"].strip():
        # (Apprise takes the spaces off a value's ends)
        q["key"], q["quoted"] = f'"{q["key"]}"', "key"
    url = f"{SCHEMA}://{urlparse(at).netloc}/{t}?" + "&".join(
        f"{k}={quote(str(v), safe='')}" for k, v in q.items() if v)
    return with_buttons(url, items)


def with_buttons(url: str, items: Sequence[Tuple[str, str, str]]) -> str:
    """The address with these buttons in place of its own. The services
    with links in the text have them there."""
    base, _, q = url.partition("?")
    if kind_of(url) in TEXT_LINKS:
        return url
    kept = [x for x in q.split("&") if x and not x.startswith("btn=")]
    if items:
        kept.append("btn=" + quote(json.dumps(
            [[t, u] for _, t, u in items], ensure_ascii=False), safe=""))
    return base + "?" + "&".join(kept)


# At the end of an "Other" destination's address (Apprise passes over
# what it doesn't know): a tgram:// there is Apprise's to send as it does,
# not a Telegram destination of Pushraker's
MARK = "prkr=other"


def kind_of(url: str) -> str:
    """The type an address is for, of the types here ("": another)."""
    if url.endswith(MARK):
        return OTHER
    return url.partition("?")[0].rsplit("/", 1)[-1] \
        if url.startswith(SCHEMA + "://") else ""


def _slack_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(
        ">", "&gt;")


def _same(text: str) -> str:
    return text


def escape_for(kind: str) -> Callable[[str], str]:
    """A text as the service shows it as typed (file and spool names)."""
    return {"slack": _slack_escape,
            "matrix": lambda t: html.escape(t, quote=False)}.get(kind, _same)


def link_for(kind: str) -> Callable[[str, str], str]:
    """A named link in the text."""
    esc = escape_for(kind)
    if kind == "slack":
        return lambda t, u: "<%s|%s>" % (
            esc(u).replace("|", "%7C"), esc(t).replace("|", "¦"))
    if kind == "matrix":
        return lambda t, u: f'<a href="{html.escape(u)}">{esc(t)}</a>'
    return lambda t, u: f"{t}: {u}"


def with_links(kind: str, text: str, links: Sequence[Tuple[str, str]]
               ) -> str:
    """The text (escaped already) and its links under it: named ones on
    one line, plain addresses a line each."""
    if not links or kind not in TEXT_LINKS:
        return text
    link = link_for(kind)
    mark = " · " if kind in ("slack", "matrix") else "\n"
    return text + "\n\n" + mark.join(link(t, u) for t, u in links)


# ---- channels ----------------------------------------------------------

def slack_channel(to: str) -> Tuple[str, str]:
    """(channel ID, the thread's first message) of an ID or a link."""
    m = RX_SLACK_LINK.fullmatch(to)
    if not m:
        return to, ""
    parent = re.search(r"(?:^|&)thread_ts=(\d+\.\d+)", m.group(4) or "")
    return m.group(1).upper(), parent.group(1) if parent else \
        f"{m.group(2)}.{m.group(3)}"


def matrix_room(to: str) -> Tuple[str, str]:
    """(room, the thread's first message) of a room or a matrix.to link."""
    m = RX_ROOM_LINK.fullmatch(to)
    return (unquote(m.group(1)), unquote(m.group(2) or "")) if m \
        else (to, "")


def people(to: str) -> List[str]:
    return [x.strip() for x in to.split(",") if x.strip()]


def tidy(kind: str, field: str, text: str) -> str:
    """settings.tidy_field, for the types here: what was pasted, as the
    service wants it."""
    if field == "service_mention":
        m = re.fullmatch(r"<(?:@|!subteam\^|!)([A-Za-z0-9]+)(?:\|[^>]*)?>", text)
        text = m.group(1) if m else text.lstrip("@")
        return text.lower() if text.lower() in (
            "here", "channel", "everyone") else text
    if field == "secret":
        if kind == "bark":
            # (the app shows the whole address: https://api.day.app/<key>/)
            # (one's own server's: its address belongs in Server URL)
            m = re.fullmatch(r"(?i)https?://api\.day\.app/([A-Za-z0-9_-]{4,64})"
                             r"(?:/\S*)?", text)
            return m.group(1) if m else text
        if kind == OTHER:
            return native_address(text)
        return text
    if field == "service_server":
        return re.sub(r"(?i)^(https?://api\.day\.app)/.*", r"\1", text)
    if kind == "slack":
        m = re.fullmatch(r"https://(?:app\.slack\.com/client/T[A-Z0-9]+|"
                         r"[a-z0-9.-]+\.slack\.com/archives)/"
                         r"([CGD][A-Z0-9]{6,20})/?(?:\?\S*)?", text, re.I) or \
            re.fullmatch(r"<[#@]([A-Z0-9]+)(?:\|[^>]*)?>", text)
        return m.group(1).upper() if m else text
    if kind == "matrix":
        m = re.fullmatch(r"matrix:(r|roomid)/([^\s?/]+)(?:\?\S*)?", text)
        return ("#" if m.group(1) == "r" else "!") + unquote(m.group(2)) \
            if m else text
    if kind == "signal":
        # (one a line, or with a ; between them)
        out = []
        for x in re.split(r"[,;]", text):
            x = x.strip()
            if re.fullmatch(r"\+[\s\d().-]+", x):
                x = re.sub(r"[\s().-]", "", x)
            elif re.fullmatch(r"[0-9A-Fa-f-]{36}", x):
                x = x.lower()
            out += [x] if x else []
        return ", ".join(out)
    if kind == "homeassistant":
        # (Home Assistant looks its actions up in lower case)
        return text.lower()
    return text


# A service's own link, and the file of Apprise's that reads it: only
# those that Pushraker has no type of its own for
NATIVE = (
    (re.compile(r"(?i)https://[a-z0-9_.-]+\.(?:logic\.azure\.[a-z]{2,12}|"
                r"(?:power|apps)platform(?:\.[a-z0-9-]{2,24}){1,3})[:/]"),
     "workflows"),
    (re.compile(r"(?i)https://chat\.googleapis\.com/"), "gchat"))


def native_address(text: str) -> str:
    """The Apprise address of a link as the service gives it (Microsoft
    Teams, Google Chat), as Apprise reads it. Another: as it is."""
    kind = next((k for rx, k in NATIVE if rx.match(text)), "")
    if not kind or not applite.has(kind):
        return text
    # (what Apprise logs about it can hold the link)
    was, log.disabled = log.disabled, True
    try:
        # (its own service asked, not every one there is, which would load
        # them all)
        service = applite.service(kind)
        found = service.parse_native_url(text)
        out = str(service(**found).url(privacy=False)) if found else ""
    except Exception:
        out = ""
    finally:
        log.disabled = was
    if "://" not in out or out.startswith("http"):
        return text
    # (Pushraker chooses this one itself: row_url)
    out = re.sub(r"(?<=[?&])overflow=[^&]*&?", "", out)
    return out.rstrip("?&")


# ---- checking the settings ------------------------------------------------

def channel_ok(kind: str, to: str) -> bool:
    if kind == "slack":
        return bool(RX_SLACK_ID.fullmatch(to) or RX_SLACK_LINK.fullmatch(to))
    if kind == "matrix":
        return bool(RX_ROOM.fullmatch(matrix_room(to)[0]))
    if kind == "signal":
        all_ = people(to)
        return 0 < len(all_) <= MAX_TO and all(
            RX_SIGNAL_TO.fullmatch(x) for x in all_)
    if kind == "mqtt":
        return mqtt.topic_ok(to)
    return bool(RX_ACTION.fullmatch(to))


RX_ADDRESS = re.compile(r"([A-Za-z0-9][A-Za-z0-9_+.-]{0,30})://\S{0,3000}")
# Those that show something on the computer Pushraker runs on (some load
# a desktop's libraries): nobody would see it, and a printer has no use
# for them
LOCAL = frozenset(("dbus", "kde", "qt", "glib", "gnome", "macosx",
                   "windows", "syslog", "blink1"))
def forget() -> None:
    """What was worked out and can be again (low RAM mode)."""
    _english.cache_clear()
    _address_problem.cache_clear()


# In a file whose kinds can't be read from its text (applite.index)
UNLISTED = frozenset(("kodi", "kodis", "xbmc", "xbmcs"))


@functools.lru_cache(maxsize=64)
def _address_problem(address: str) -> Tuple[str, str]:
    """(what's wrong, the kind) with an Apprise address: "shape",
    "unknown" (this Apprise has no such service), "local", "library" (it
    needs one that isn't installed), "parts"; or ("", kind)."""
    m = RX_ADDRESS.fullmatch(address)
    kind = m.group(1).lower() if m else ""
    if not kind or kind in ("http", "https"):
        return "shape", kind
    if kind in LOCAL:
        return "local", kind
    if kind in applite.OWN or not (kind in UNLISTED or applite.has(kind)):
        return "unknown", kind
    import apprise
    try:
        got = apprise.Apprise.instantiate(address)
        if got is not None:
            # (Apprise would take its login to another server: refused)
            return "parts" if applite.astray(
                address + ("&" if "?" in address else "?") + MARK,
                [got]) else "", kind
    except Exception:
        pass
    return ("parts" if applite.usable(kind) else "library"), kind


def check_address(address: str) -> str:
    """Why an Apprise address can't be used, for the user; "" when it
    can."""
    # (what Apprise logs about it can hold the address)
    was, log.disabled = log.disabled, True
    try:
        what, kind = _address_problem(address)
    finally:
        log.disabled = was
    name = f"{kind}://"
    if what == "shape":
        return i18n.t("srv.svc.other.shape")
    if what == "local":
        return i18n.t("srv.svc.other.local", kind=name)
    if what == "unknown":
        import apprise
        return i18n.t("srv.svc.other.unknown", kind=name,
                      version=apprise.__version__)
    if what == "library":
        return i18n.t("srv.svc.other.library", kind=name)
    if what == "parts":
        return i18n.t("srv.svc.other.parts", kind=name)
    return ""


def problem(v: Dict[str, Any], server: Callable[[str], str]
            ) -> Optional[Tuple[str, str]]:
    """The first of what's wrong with a destination's settings, or None."""
    return next(iter(problems(v, server)), None)


def problems(v: Dict[str, Any], server: Callable[[str], str]
             ) -> List[Tuple[str, str]]:
    """All that's wrong with a destination's settings, one a field: (text,
    field). v: settings.view; tidied in place. server: an address as it is
    stored, "" when it isn't one."""
    t = v["provider"]
    if t == OTHER:
        why = check_address(v["secret"]) if v["secret"] else \
            i18n.t("srv.svc.other.shape")
        return [(why, "secret")] if why else []
    out: List[Tuple[str, str]] = []
    label = LABELS[t]
    v["service_server"] = v["service_server"].rstrip("/")
    if t == "mqtt":
        at = mqtt.address(v["service_server"])
        if at:
            v["service_server"] = at
        else:
            out.append((i18n.t("srv.svc.bad.broker"), "service_server"))
        for key in ("service_user", "secret"):
            if not RX_LOGIN.fullmatch(v[key]):
                out.append((i18n.t("srv.svc.bad.login"), key))
        if v["secret"] and not v["service_user"]:
            out.append((i18n.t("srv.svc.bad.login.user"), "service_user"))
        if v["service_user"] and not v["secret"]:
            # (one restored from a backup: a backup has no passwords)
            out.append((i18n.t("srv.svc.bad.login.password"), "secret"))
    elif t in SERVERS and not (t in PUBLIC and not v["service_server"]):
        at = server(v["service_server"])
        if at:
            v["service_server"] = at
        elif addresses.has_login(v["service_server"]):
            out.append((i18n.t("srv.set.dest.login"), "service_server"))
        else:
            out.append((i18n.t("srv.svc.bad.server", service=label,
                               example=EXAMPLES[t]), "service_server"))
    if t in USERS:
        if t == "signal":
            v["service_user"] = re.sub(r"[\s().-]", "", v["service_user"])
        if not RX_USER[t].fullmatch(v["service_user"]):
            out.append((i18n.t("srv.svc.bad.number") if t == "signal" else
                        i18n.t("srv.svc.bad.user", service=label),
                        "service_user"))
    if t in RX_SECRET and not RX_SECRET[t].fullmatch(v["secret"]):
        out.append(({
            "slack": lambda: i18n.t("srv.svc.bad.slack"),
            "bark": lambda: i18n.t("srv.svc.bad.bark")}.get(
                t, lambda: i18n.t("srv.svc.bad.token", service=label))(),
            "secret"))
    if t in MENTIONS:
        v["service_mention"] = v["service_mention"].lstrip("@")
        if not RX_MENTION[t].fullmatch(v["service_mention"]):
            out.append((i18n.t("srv.svc.bad.mention", service=label),
                        "service_mention"))
    if t in CHANNELS and v["service_channel"] and \
            not channel_ok(t, v["service_channel"]):
        out.append((channel_problem(t), "service_channel"))
    return out


def channel_problem(t: str) -> str:
    if t == "slack":
        return i18n.t("srv.svc.bad.channel.slack")
    if t == "matrix":
        return i18n.t("srv.svc.bad.channel.matrix")
    if t == "signal":
        return i18n.t("srv.svc.bad.channel.signal", max=MAX_TO)
    if t == "mqtt":
        return i18n.t("srv.svc.bad.channel.mqtt", max=mqtt.TOPIC_MAX)
    return i18n.t("srv.svc.bad.channel.homeassistant")


# ---- what the page draws --------------------------------------------------

EXAMPLES = {"matrix": "https://matrix.example.com",
            "signal": "http://192.168.1.10:8080",
            "homeassistant": "http://homeassistant.local:8123",
            "bark": "https://api.day.app",
            "mqtt": "192.168.1.30"}


def channel_labels() -> Dict[str, str]:
    """The name of each type's channel."""
    return {"slack": i18n.t("srv.svc.chan.slack"),
            "matrix": i18n.t("srv.svc.chan.matrix"),
            "signal": i18n.t("srv.svc.chan.signal"),
            "homeassistant": i18n.t("srv.svc.chan.homeassistant"),
            "mqtt": i18n.t("srv.svc.chan.mqtt")}


def describe() -> Dict[str, Dict[str, Any]]:
    """Each type's form: its ? (tip), its fields (label, tip, an example;
    missing: what it says when empty) and what the page warns of."""
    tips = {"slack": i18n.t("srv.svc.tip.slack"),
            "matrix": i18n.t("srv.svc.tip.matrix"),
            "signal": i18n.t("srv.svc.tip.signal"),
            "homeassistant": i18n.t("srv.svc.tip.homeassistant"),
            "bark": i18n.t("srv.svc.tip.bark"),
            "mqtt": i18n.t("srv.svc.tip.mqtt"),
            OTHER: i18n.t("srv.svc.tip.other")}
    secrets = {
        "slack": (i18n.t("srv.svc.secret.slack"),
                  i18n.t("srv.svc.secret.slack.tip"), "xoxb-..."),
        "matrix": (i18n.t("srv.svc.secret.matrix"),
                   i18n.t("srv.svc.secret.matrix.tip"), ""),
        "homeassistant": (i18n.t("srv.svc.secret.homeassistant"),
                          i18n.t("srv.svc.secret.homeassistant.tip"), ""),
        "bark": (i18n.t("srv.svc.secret.bark"),
                 i18n.t("srv.svc.secret.bark.tip"), ""),
        "mqtt": (i18n.t("srv.svc.secret.mqtt"), "", ""),
        OTHER: (i18n.t("srv.svc.secret.other"),
                i18n.t("srv.svc.secret.other.tip"), "service://...")}
    users = {"signal": (i18n.t("srv.svc.user.signal"),
                        i18n.t("srv.svc.user.signal.tip"), "+15551234567"),
             "mqtt": (i18n.t("srv.svc.user.mqtt"),
                      i18n.t("srv.svc.user.mqtt.tip"), "")}
    mentions = {"slack": i18n.t("srv.svc.mention.slack.tip")}
    channels = {"slack": i18n.t("srv.svc.chan.slack.tip"),
                "matrix": i18n.t("srv.svc.chan.matrix.tip"),
                "signal": i18n.t("srv.svc.chan.signal.tip"),
                "homeassistant": i18n.t("srv.svc.chan.homeassistant.tip"),
                "mqtt": i18n.t("srv.svc.chan.mqtt.tip")}
    warnings = {OTHER: i18n.t("srv.svc.warn.other"),
                "bark": i18n.t("srv.svc.warn.bark"),
                "matrix": i18n.t("srv.svc.warn.matrix")}
    out: Dict[str, Dict[str, Any]] = {}
    for t in TYPES + (OTHER,):
        fields: List[Dict[str, Any]] = []

        def add(key: str, label: str, tip: str = "", example: str = "",
                optional: bool = False) -> None:
            fields.append({"key": key, "label": label, "tip": tip,
                           "example": example, "optional": optional})
        if t in SERVERS:
            add("service_server", i18n.t(
                "srv.svc.broker" if t == "mqtt" else "srv.svc.server"),
                i18n.t("srv.svc.server.signal.tip") if t == "signal" else "",
                EXAMPLES[t], t in PUBLIC)
        if t in users:
            add("service_user", *users[t], optional=t in OPEN)
        if t in secrets:
            add("secret", *secrets[t], optional=t in OPEN)
        if t in mentions:
            add("service_mention", i18n.t("srv.svc.mention"), mentions[t],
                "", True)
        # (name: a new destination's, which is stored: in English)
        out[t] = {"name": LABELS[t], "label": LABELS[t], "tip": tips[t],
                  "fields": fields,
                  "warning": warnings.get(t, ""),
                  "channel_tip": channels.get(t, "")}
    return out
