# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Slack, Matrix, Signal, Mattermost, Rocket.Chat, Home Assistant, Bark
and Pushbullet, and any other service by its Apprise address.

This file has their settings, addresses and texts; servicesend.py sends.
(It is imported with settings.py, before Apprise is: nothing here may load
Apprise at import.)

The eight are sent by Pushraker, not by Apprise's own services of those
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

from . import applite, i18n

SCHEMA = "psvc"
OTHER = "apprise"
log = logging.getLogger("apprise")

# In the order of the page's list
TYPES = ("slack", "matrix", "signal", "mattermost", "rocketchat",
         "homeassistant", "bark", "pushbullet")
LABELS = {"slack": "Slack", "matrix": "Matrix", "signal": "Signal",
          "mattermost": "Mattermost", "rocketchat": "Rocket.Chat",
          "homeassistant": "Home Assistant", "bark": "Bark",
          "pushbullet": "Pushbullet", OTHER: "Apprise"}
# Those with a server of the user's own, and the ones that have a public
# one (used when the field is left empty)
SERVERS = ("matrix", "signal", "mattermost", "rocketchat", "homeassistant",
           "bark")
PUBLIC = {"bark": "https://api.day.app", "slack": "https://slack.com",
          "pushbullet": "https://api.pushbullet.com"}
# Each printer's own channel, always needed
CHANNELS = ("slack", "matrix", "signal", "mattermost", "rocketchat",
            "homeassistant")
USERS = ("signal", "rocketchat")            # an account beside the secret
MENTIONS = ("slack", "mattermost", "rocketchat")
SECRETS = tuple(t for t in TYPES if t != "signal") + (OTHER,)
# The links go in the text; the others have buttons (Home Assistant), or
# one address to open (Bark)
TEXT_LINKS = tuple(t for t in TYPES if t not in ("homeassistant", "bark")) \
    + (OTHER,)
# Texts longer than this are cut: (counted in characters?, limit)
LIMITS = {
    "slack": (True, 3500),          # Slack advises 4000
    "matrix": (True, 12000),        # an event is 64 KB, the text in it twice
    "signal": (False, 2000),        # one message
    "mattermost": (True, 15000),    # 16383
    "rocketchat": (True, 4500),     # 5000 unless the server's was changed
    "homeassistant": (False, 2500),  # Apple's 4 KB for all of it
    "bark": (False, 2500),
    "pushbullet": (True, 4000)}

RX_SECRET = {
    "slack": re.compile(r"xox[bp]-[A-Za-z0-9-]{10,250}"),
    "matrix": re.compile(r"[\x21-\x7e]{8,2000}"),
    "mattermost": re.compile(r"[a-z0-9]{26}"),
    "rocketchat": re.compile(r"[A-Za-z0-9_-]{20,128}"),
    "homeassistant": re.compile(r"[A-Za-z0-9_.-]{20,1000}"),
    "bark": re.compile(r"[A-Za-z0-9_-]{4,64}"),
    "pushbullet": re.compile(r"[A-Za-z0-9_.-]{16,128}")}
RX_PHONE = re.compile(r"\+\d{6,15}")
RX_USER = {"signal": RX_PHONE,
           "rocketchat": re.compile(r"[A-Za-z0-9]{10,64}")}
RX_SLACK_ID = re.compile(r"[CGD][A-Z0-9]{6,20}")
RX_SLACK_LINK = re.compile(
    r"https://[a-z0-9.-]+\.slack\.com/archives/([CGD][A-Z0-9]{6,20})/"
    r"p(\d{10})(\d{6})(?:\?(\S*))?", re.I)
_ROOM = r"[!#][^\s/?]+"
RX_ROOM = re.compile(_ROOM)
RX_ROOM_LINK = re.compile(r"https://matrix\.to/#/(" + _ROOM
                          + r")(?:/(\$[^\s/?]+))?/?(?:\?\S*)?")
RX_MM_ID = re.compile(r"[a-z0-9]{26}")
RX_MM_LINK = re.compile(r"https?://\S+/pl/([a-z0-9]{26})/?")
RX_ROCKET = re.compile(r"[#@]?[\w.\-]{1,120}")
RX_ROCKET_LINK = re.compile(r"https?://[^\s?]+/(?:channel|group)/"
                            r"([^\s/?]+)\?(?:\S*&)?msg=([A-Za-z0-9]+)\S*")
RX_SIGNAL_TO = re.compile(r"\+\d{6,15}|group\.[A-Za-z0-9+/=_-]{8,200}|"
                          r"[A-Za-z_]\w{2,31}\.\d{2,9}")
RX_ACTION = re.compile(r"(?:notify\.)?[a-z0-9_]{1,120}")
MAX_TO = 5
RX_MENTION = {
    "slack": re.compile(r"|[UW][A-Z0-9]{6,20}|S[A-Z0-9]{6,20}|here|channel|"
                        r"everyone"),
    "mattermost": re.compile(r"|[\w.\-]{1,64}"),
    "rocketchat": re.compile(r"|[\w.\-]{1,64}")}


# ---- why a send failed ----------------------------------------------------

# Each reason in English (logged, compared and kept in the history) and
# its text's key; {service} isn't in them: the line they are in names it
CAUSES = {
    "token": "srv.svc.why.token",
    "scope": "srv.svc.why.scope",
    "channel": "srv.svc.why.channel",
    "join": "srv.svc.why.join",
    "invite": "srv.svc.why.invite",
    "number": "srv.svc.why.number",
    "recipient": "srv.svc.why.recipient",
    "action": "srv.svc.why.action",
    "device": "srv.svc.why.device",
    "quota": "srv.svc.why.quota",
    "busy": "srv.svc.why.busy",
    "large": "srv.svc.why.large",
    "moved": "srv.svc.why.moved",
    "odd": "srv.svc.why.odd"}
# Those that waiting doesn't put right: not tried again
FINAL = frozenset(("token", "scope", "channel", "join", "invite", "number",
                   "recipient", "action", "device", "quota", "moved"))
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
    return own or PUBLIC.get(s["provider"], "")


def ready(s: Dict[str, Any]) -> bool:
    """Everything a send needs is filled in."""
    t = s["provider"]
    return bool((t not in SECRETS or s["secret"])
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


def _md_escape(text: str) -> str:
    return re.sub(r"([\\`*_\[\]<>#|~])", r"\\\1", text)


def _same(text: str) -> str:
    return text


def escape_for(kind: str) -> Callable[[str], str]:
    """A text as the service shows it as typed (file and spool names)."""
    return {"slack": _slack_escape, "mattermost": _md_escape,
            "matrix": lambda t: html.escape(t, quote=False)}.get(kind, _same)


def link_for(kind: str) -> Callable[[str, str], str]:
    """A named link in the text."""
    esc = escape_for(kind)
    if kind == "slack":
        return lambda t, u: "<%s|%s>" % (
            esc(u).replace("|", "%7C"), esc(t).replace("|", "¦"))
    if kind == "matrix":
        return lambda t, u: f'<a href="{html.escape(u)}">{esc(t)}</a>'
    if kind in ("mattermost", "rocketchat"):
        return lambda t, u: "[%s](%s)" % (
            esc(t), u.replace(")", "%29").replace(" ", "%20"))
    return lambda t, u: f"{t}: {u}"


def with_links(kind: str, text: str, links: Sequence[Tuple[str, str]]
               ) -> str:
    """The text (escaped already) and its links under it: named ones on
    one line, plain addresses a line each."""
    if not links or kind not in TEXT_LINKS:
        return text
    link = link_for(kind)
    mark = " · " if kind in ("slack", "matrix", "mattermost", "rocketchat") \
        else "\n"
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
    m = RX_ROOM_LINK.fullmatch(unquote(to))
    return (m.group(1), m.group(2) or "") if m else (to, "")


def people(to: str) -> List[str]:
    return [x.strip() for x in to.split(",") if x.strip()]


# ---- checking the settings ------------------------------------------------

def channel_ok(kind: str, to: str) -> bool:
    if kind == "slack":
        return bool(RX_SLACK_ID.fullmatch(to) or RX_SLACK_LINK.fullmatch(to))
    if kind == "matrix":
        return bool(RX_ROOM.fullmatch(to)
                    or RX_ROOM_LINK.fullmatch(unquote(to)))
    if kind == "mattermost":
        return bool(RX_MM_ID.fullmatch(to) or RX_MM_LINK.fullmatch(to))
    if kind == "rocketchat":
        return bool(RX_ROCKET.fullmatch(to) or RX_ROCKET_LINK.fullmatch(to))
    if kind == "signal":
        all_ = people(to)
        return 0 < len(all_) <= MAX_TO and all(
            RX_SIGNAL_TO.fullmatch(x) for x in all_)
    return bool(RX_ACTION.fullmatch(to))


RX_ADDRESS = re.compile(r"([A-Za-z0-9][A-Za-z0-9_+.-]{0,30})://\S{0,3000}")
# Those that show something on the computer Pushraker runs on (some load
# a desktop's libraries): nobody would see it, and a printer has no use
# for them
LOCAL = frozenset(("dbus", "kde", "qt", "glib", "gnome", "macosx",
                   "windows", "syslog", "blink1"))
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
        if apprise.Apprise.instantiate(address) is not None:
            return "", kind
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


def problem(v: Dict[str, Any], server_ok: Callable[[str], bool]
            ) -> Optional[Tuple[str, str]]:
    """What's wrong with a destination's settings: (text, field), or None.
    v: settings.view; tidied in place."""
    t = v["provider"]
    if t == OTHER:
        why = check_address(v["secret"]) if v["secret"] else \
            i18n.t("srv.svc.other.shape")
        return (why, "secret") if why else None
    label = LABELS[t]
    v["service_server"] = v["service_server"].rstrip("/")
    if t in SERVERS and not (t in PUBLIC and not v["service_server"]) \
            and not server_ok(v["service_server"]):
        return i18n.t("srv.svc.bad.server", service=label,
                      example=EXAMPLES[t]), "service_server"
    if t in USERS:
        if t == "signal":
            v["service_user"] = re.sub(r"[\s().-]", "", v["service_user"])
        if not RX_USER[t].fullmatch(v["service_user"]):
            return (i18n.t("srv.svc.bad.number") if t == "signal" else
                    i18n.t("srv.svc.bad.user", service=label)), \
                "service_user"
    if t in SECRETS and not RX_SECRET[t].fullmatch(v["secret"]):
        return {
            "slack": lambda: i18n.t("srv.svc.bad.slack"),
            "bark": lambda: i18n.t("srv.svc.bad.bark")}.get(
                t, lambda: i18n.t("srv.svc.bad.token", service=label))(), \
            "secret"
    if t in MENTIONS:
        v["service_mention"] = v["service_mention"].lstrip("@")
        if not RX_MENTION[t].fullmatch(v["service_mention"]):
            return i18n.t("srv.svc.bad.mention", service=label), \
                "service_mention"
    if t in CHANNELS and v["service_channel"] and \
            not channel_ok(t, v["service_channel"]):
        return channel_problem(t), "service_channel"
    return None


def channel_problem(t: str) -> str:
    if t == "slack":
        return i18n.t("srv.svc.bad.channel.slack")
    if t == "matrix":
        return i18n.t("srv.svc.bad.channel.matrix")
    if t == "mattermost":
        return i18n.t("srv.svc.bad.channel.mattermost")
    if t == "rocketchat":
        return i18n.t("srv.svc.bad.channel.rocketchat")
    if t == "signal":
        return i18n.t("srv.svc.bad.channel.signal", max=MAX_TO)
    return i18n.t("srv.svc.bad.channel.homeassistant")


# ---- what the page draws --------------------------------------------------

EXAMPLES = {"matrix": "https://matrix.example.com",
            "signal": "http://192.168.1.10:8080",
            "mattermost": "https://mattermost.example.com",
            "rocketchat": "https://chat.example.com",
            "homeassistant": "http://homeassistant.local:8123",
            "bark": "https://api.day.app"}


def channel_labels() -> Dict[str, str]:
    """The name of each type's channel."""
    return {"slack": i18n.t("srv.svc.chan.slack"),
            "matrix": i18n.t("srv.svc.chan.matrix"),
            "signal": i18n.t("srv.svc.chan.signal"),
            "mattermost": i18n.t("srv.svc.chan.mattermost"),
            "rocketchat": i18n.t("srv.svc.chan.rocketchat"),
            "homeassistant": i18n.t("srv.svc.chan.homeassistant")}


def describe() -> Dict[str, Dict[str, Any]]:
    """Each type's form: its ? (tip), its fields (label, tip, an example;
    missing: what it says when empty) and what the page warns of."""
    tips = {"slack": i18n.t("srv.svc.tip.slack"),
            "matrix": i18n.t("srv.svc.tip.matrix"),
            "signal": i18n.t("srv.svc.tip.signal"),
            "mattermost": i18n.t("srv.svc.tip.mattermost"),
            "rocketchat": i18n.t("srv.svc.tip.rocketchat"),
            "homeassistant": i18n.t("srv.svc.tip.homeassistant"),
            "bark": i18n.t("srv.svc.tip.bark"),
            "pushbullet": i18n.t("srv.svc.tip.pushbullet"),
            OTHER: i18n.t("srv.svc.tip.other")}
    secrets = {
        "slack": (i18n.t("srv.svc.secret.slack"),
                  i18n.t("srv.svc.secret.slack.tip"), "xoxb-..."),
        "matrix": (i18n.t("srv.svc.secret.matrix"),
                   i18n.t("srv.svc.secret.matrix.tip"), ""),
        "mattermost": (i18n.t("srv.svc.secret.mattermost"),
                       i18n.t("srv.svc.secret.mattermost.tip"), ""),
        "rocketchat": (i18n.t("srv.svc.secret.rocketchat"),
                       i18n.t("srv.svc.secret.rocketchat.tip"), ""),
        "homeassistant": (i18n.t("srv.svc.secret.homeassistant"),
                          i18n.t("srv.svc.secret.homeassistant.tip"), ""),
        "bark": (i18n.t("srv.svc.secret.bark"),
                 i18n.t("srv.svc.secret.bark.tip"), ""),
        "pushbullet": (i18n.t("srv.svc.secret.pushbullet"),
                       i18n.t("srv.svc.secret.pushbullet.tip"), ""),
        OTHER: (i18n.t("srv.svc.secret.other"),
                i18n.t("srv.svc.secret.other.tip"), "service://...")}
    users = {"signal": (i18n.t("srv.svc.user.signal"),
                        i18n.t("srv.svc.user.signal.tip"), "+15551234567"),
             "rocketchat": (i18n.t("srv.svc.user.rocketchat"),
                            i18n.t("srv.svc.user.rocketchat.tip"), "")}
    mentions = {"slack": i18n.t("srv.svc.mention.slack.tip"),
                "mattermost": i18n.t("srv.svc.mention.mattermost.tip"),
                "rocketchat": i18n.t("srv.svc.mention.rocketchat.tip")}
    channels = {"slack": i18n.t("srv.svc.chan.slack.tip"),
                "matrix": i18n.t("srv.svc.chan.matrix.tip"),
                "signal": i18n.t("srv.svc.chan.signal.tip"),
                "mattermost": i18n.t("srv.svc.chan.mattermost.tip"),
                "rocketchat": i18n.t("srv.svc.chan.rocketchat.tip"),
                "homeassistant": i18n.t("srv.svc.chan.homeassistant.tip")}
    warnings = {OTHER: i18n.t("srv.svc.warn.other"),
                "bark": i18n.t("srv.svc.warn.bark"),
                "matrix": i18n.t("srv.svc.warn.matrix"),
                "pushbullet": i18n.t("srv.svc.warn.pushbullet")}
    out: Dict[str, Dict[str, Any]] = {}
    for t in TYPES + (OTHER,):
        fields: List[Dict[str, Any]] = []

        def add(key: str, label: str, tip: str = "", example: str = "",
                optional: bool = False) -> None:
            fields.append({"key": key, "label": label, "tip": tip,
                           "example": example, "optional": optional})
        if t in SERVERS:
            add("service_server", i18n.t("srv.svc.server"),
                i18n.t("srv.svc.server.signal.tip") if t == "signal" else "",
                EXAMPLES[t], t in PUBLIC)
        if t in users:
            add("service_user", *users[t])
        if t in secrets:
            add("secret", *secrets[t])
        if t in mentions:
            add("service_mention", i18n.t("srv.svc.mention"), mentions[t],
                "", True)
        # (name: a new destination's, which is stored: in English)
        out[t] = {"name": LABELS[t], "label": LABELS[t], "tip": tips[t],
                  "fields": fields,
                  "warning": warnings.get(t, ""),
                  "channel_tip": channels.get(t, "")}
    return out
