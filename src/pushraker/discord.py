# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

# Sends to Discord (sending.py), by two kinds of address:
#
#   discordwh://<webhook id>/<webhook token>?name=U1&ping=<mention>
#       A server channel, through a channel webhook.
#   discorddm://<bot token>@<user id>
#
# silent=yes sends without a phone notification sound (Discord's @silent).
#       A direct message from the user's own bot. Discord only lets a bot
#       message someone it shares a server with.
#
# Each notification is one embed: the title, the text (Markdown), the side
# line's colour from the priority (Discord has no priorities of its own:
# red for high and max, blue for min and low, none for default), and the
# image inside the embed.
#
# With the status card on (discord_card), the component hands over the
# printer's state for each message (carry_card) and the embed gets fields:
#
#   Status | Extruder | Bed
#   Progress ██████░░░░ 60%                      (during a print)
#   Print time | ETA | Layer
#   File
#   footer: the printer's name, and the time it was sent
#
# (its colour, too, is the priority's).
#
# This file may be distributed under the terms of the GNU GPLv3 license.

from __future__ import annotations
import json
import logging
import datetime
import os
import re
import threading
from typing import Any, Dict, List, Optional, Tuple

from . import answers, i18n, sending, services, web

API = "https://discord.com/api/v10"
USER_AGENT = ("DiscordBot (https://github.com/paxx12-snapmaker-u1/"
              "SnapmakerU1-Extended-Firmware, 1)")
TIMEOUT = (10., 60.)      # connect, read: same as the component
# Embed bar colours, matching the spool pictures
COLOURS = {"info": 0x5F6269, "success": 0x24743A, "warning": 0xC46800,
           "failure": 0xB02626}
# The side line by priority (?priority=): default has none
PRIORITY_COLOURS = {"max": 0xB02626, "high": 0xB02626,
                    "low": 0x3498DB, "min": 0x3498DB}
TITLE_MAX = 256
TEXT_MAX = 4096
# Error codes: https://discord.com/developers/docs/topics/opcodes-and-status-codes
CANNOT_DM = 50007
UNKNOWN_WEBHOOK = 10015
NEEDS_THREAD = 220001
SUPPRESS_NOTIFICATIONS = 1 << 12
FIELD_VALUE_MAX = 1024
# The status card: each printer state's sign, text (its key: i18n.py) and
# color
CARD_STATES = {
    "printing": ("🖨️", "srv.cmp.card.printing", 0x00FF00),
    "paused": ("⏸️", "srv.cmp.card.paused", 0xF39C12),
    "complete": ("✅", "srv.cmp.card.complete", 0x00FF00),
    "cancelled": ("🚫", "srv.cmp.card.cancelled", 0x95A5A6),
    "error": ("❌", "srv.cmp.card.error", COLOURS["failure"]),
    "standby": ("✅", "srv.cmp.card.ready", 0x3498DB),
}

_dm_channels: Dict[Tuple[str, str], str] = {}
# The status card of the message this thread is sending (carry_card)
_sending = threading.local()
log = logging.getLogger(sending.LOG)


def escape(text: str) -> str:
    """Markdown special characters shown as typed (file names, spool
    names)."""
    for c in "\\*_~`|>[]#":
        text = text.replace(c, "\\" + c)
    return text


def link(name: str, url: str) -> str:
    return f"[{escape(name)}]({url.replace(')', '%29').replace(' ', '%20')})"


def with_links(text: str, links: str) -> str:
    """The text (escaped already) and its links under it, within an
    embed's limit: escaping makes a text longer (a \\ before each _ of a
    file name), and what was over was cut off the end, the links first.
    The text is shortened instead, at a line's end where one is near."""
    tail = "\n\n" + links if links else ""
    if len(text) + len(tail) <= TEXT_MAX:
        return text + tail
    cut = text[:max(0, TEXT_MAX - len(tail) - 1)]
    line = cut.rfind("\n")
    if line > len(cut) - 300:
        cut = cut[:line]
    elif (len(cut) - len(cut.rstrip("\\"))) % 2:
        cut = cut[:-1]          # (not half of an escaped character)
    return cut.rstrip() + "…" + tail


def _why(e: Exception) -> str:
    """A failed request, without its URL (which holds the webhook token):
    only the kind of failure."""
    if isinstance(e, web.Timeout):
        return "timed out"
    if isinstance(e, web.ConnectionError):
        return "connection failed"
    return type(e).__name__


def _error(r: web.Response) -> Tuple[int, str]:
    try:
        data = r.json()
        code = int(data.get("code") or 0)
        # (its words only with a number of Discord's own: what something in
        # between answers can have the webhook's address in it, and this
        # goes to the log)
        return code, str(data.get("message") or "") if code else ""
    except (ValueError, AttributeError, TypeError):
        return 0, ""


def _failed(got: Dict[str, Any]) -> bool:
    """Discord's error object (a message has an id)."""
    return "id" not in got and bool(
        isinstance(got.get("code"), int) and got["code"] or got.get("errors"))


def _id(r: web.Response) -> str:
    try:
        got = r.json()
    except ValueError:
        return ""
    return str(got.get("id") or "") if isinstance(got, dict) else ""


def _post(url: str, headers: Dict[str, str], payload: Dict[str, Any],
          attach: Any) -> web.Response:
    """Post a message, with the first attachment shown inside the embed
    (a picture) or under it (a file)."""
    path = sending.picture(attach)
    headers = dict(headers, **{"User-Agent": USER_AGENT})
    if not path:
        return web.post(url, headers=headers, json=payload,
                             timeout=TIMEOUT)
    ext = os.path.splitext(path)[1].lower()
    if ext in (".json", ".txt"):
        # A file (a settings backup), under its own name, not in the embed
        name, mime = os.path.basename(path), "application/json"
    else:
        name, mime = "image" + (ext or ".jpg"), "image/jpeg"
        payload["embeds"][0]["image"] = {"url": f"attachment://{name}"}
    payload["attachments"] = [{"id": 0, "filename": name}]
    with open(path, "rb") as f:
        return web.post(
            url, headers=headers, timeout=TIMEOUT,
            data={"payload_json": json.dumps(payload)},
            files={"files[0]": (name, f, mime)})


def carry_card(ap: Any, card: Optional[Dict[str, Any]]) -> None:
    """The status card (None: none) of the next message these services
    send. Each has its own: found by the message's title, two
    printers' messages of one title sent at once had one card between
    them."""
    try:
        services = list(ap)
    except TypeError:
        return
    for srv in services:
        srv._pushraker_card = card
        if card is not None and hasattr(srv, "send") \
                and not getattr(srv, "_pushraker_carries", False):
            srv.send = _carrying(srv, srv.send)
            srv._pushraker_carries = True


def _carrying(srv: Any, send: Any) -> Any:
    """A service's send(), its card known to the thread that runs it."""
    def run(*args: Any, **kwargs: Any) -> Any:
        _sending.card = getattr(srv, "_pushraker_card", None)
        try:
            return send(*args, **kwargs)
        finally:
            _sending.card = None
    return run


def _progress_bar(progress: float) -> str:
    progress = min(max(progress, 0.), 1.)
    filled = int(progress * 10)
    return "%s %d%%" % ("█" * filled + "░" * (10 - filled),
                        int(progress * 100))


def _heater(value: Any) -> str:
    """(temperature, target) as 205°C / 210°C; the target left out when
    the heater is off."""
    temp, target = value
    if not target:
        return "%d°C" % round(float(temp))
    return "%d°C / %d°C" % (round(float(temp)), round(float(target)))


def _drop_line(text: str, filename: str) -> str:
    """The text without its file name line (the File field says it)."""
    names = {filename, escape(filename)}
    base = filename.rsplit("/", 1)[-1]
    names |= {base, escape(base)}
    lines = [ln for ln in text.split("\n") if ln.strip() not in names]
    return "\n".join(lines).strip("\n")


def card_embed(embed: Dict[str, Any], card: Dict[str, Any],
               notify_type: str) -> None:
    """Add the status card to an embed. `card` (from the component):
    state, extruder and bed ((temperature, target)), progress (0..1),
    print_time, eta (Unix time), layer, layers, total_time, file, name,
    extruder_label (the toolhead in use, on printers with several); any
    may be missing."""
    state = str(card.get("state") or "")
    sign, text, color = CARD_STATES.get(state, ("", "", None))
    label = f"{sign} {i18n.t(text)}" if text else ""
    fields: List[Dict[str, Any]] = []
    if label:
        fields.append({"name": i18n.t("srv.cmp.card.status"),
                       "value": label, "inline": True})
    for key, name in (("extruder", card.get("extruder_label")
                       or i18n.t("srv.cmp.card.extruder")),
                      ("bed", i18n.t("srv.cmp.card.bed")),
                      ("chamber", i18n.t("srv.cmp.card.chamber"))):
        if card.get(key):
            fields.append({"name": name, "value": _heater(card[key]),
                           "inline": True})
    file = str(card.get("file") or "")
    if file and state in ("printing", "paused"):
        if card.get("progress") is not None:
            fields.append({"name": i18n.t("srv.cmp.card.progress"),
                           "value": _progress_bar(float(card["progress"])),
                           "inline": False})
        if card.get("print_time"):
            fields.append({"name": i18n.t("srv.cmp.card.time"),
                           "value": str(card["print_time"]), "inline": True})
        if card.get("eta"):
            # Discord shows <t:...> in each reader's own time zone
            fields.append({"name": i18n.t("srv.cmp.card.eta"),
                           "value": f"<t:{int(card['eta'])}:t>",
                           "inline": True})
        if card.get("layer") and card.get("layers"):
            fields.append({"name": i18n.t("srv.cmp.card.layer"), "value": "%d / %d" % (
                int(card["layer"]), int(card["layers"])), "inline": True})
    elif file and state in ("complete", "cancelled", "error"):
        if state == "complete":
            # A finished print's progress: full
            fields.append({"name": i18n.t("srv.cmp.card.progress"), "value": _progress_bar(1.0),
                           "inline": False})
        if card.get("total_time"):
            fields.append({"name": i18n.t("srv.cmp.card.total"),
                           "value": str(card["total_time"]), "inline": True})
    if file and state in CARD_STATES and state != "standby":
        fields.append({"name": i18n.t("srv.cmp.card.file"),
                       "value": escape(file)[:FIELD_VALUE_MAX],
                       "inline": False})
        embed["description"] = _drop_line(embed.get("description", ""),
                                          file)
    if fields:
        embed["fields"] = fields
    if notify_type == "failure":
        embed["color"] = COLOURS["failure"]
    elif color is not None:
        embed["color"] = color
    if card.get("name"):
        embed["footer"] = {"text": str(card["name"])[:TITLE_MAX]}
    embed["timestamp"] = datetime.datetime.now(
        datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    if not embed.get("description"):
        embed.pop("description", None)


def _payload(body: str, title: str, notify_type: Any, qsd: Dict[str, str],
             content: str = "", card: Optional[Dict[str, Any]] = None
             ) -> Dict[str, Any]:
    embed = {"title": title[:TITLE_MAX], "description": body[:TEXT_MAX],
             "color": COLOURS.get(str(notify_type), COLOURS["info"])}
    card = card or getattr(_sending, "card", None)
    if card:
        try:
            carded = dict(embed)
            card_embed(carded, card, str(notify_type))
            embed = carded
        except Exception as e:
            # The message goes out all the same, as the plain embed
            log.warning("Discord: status card left out (%s)", e)
    if qsd.get("priority"):
        # Discord has no priorities: the side line stands in for them
        colour = PRIORITY_COLOURS.get(str(qsd["priority"]))
        if colour is None:
            embed.pop("color", None)
        else:
            embed["color"] = colour
    payload: Dict[str, Any] = {"embeds": [embed]}
    if qsd.get("silent") == "yes":
        payload["flags"] = SUPPRESS_NOTIFICATIONS
    if content:
        payload["content"] = content
        # Only the mention in the settings may ping
        payload["allowed_mentions"] = {"parse": ["everyone", "roles",
                                                 "users"]}
    else:
        payload["allowed_mentions"] = {"parse": []}
    return payload


def mention(value: str) -> str:
    """Settings value to a Discord mention: a user ID, role:ID,
    everyone or here."""
    v = (value or "").strip()
    if v in ("everyone", "here"):
        return "@" + v
    if v.startswith("role:"):
        return f"<@&{v[5:]}>"
    return f"<@{v}>" if v else ""


# (discord: written by hand in moonraker.conf)
@sending.sender("discordwh", "discord", stay=True)
def send_webhook(body: str, title: str, notify_type: Any, attach: Any,
                 meta: Dict[str, Any]) -> bool:
    hook_id = meta["host"]
    token = meta["fullpath"].strip("/")
    qsd = meta["qsd"]
    payload = _payload(body, title, notify_type, qsd,
                       mention(qsd.get("ping", "")))
    # (Discord refuses the whole message for a name with one of these in it:
    # sent under the webhook's own name, the printer's is at the bottom)
    if qsd.get("name") and not re.search("clyde|discord", qsd["name"], re.I):
        payload["username"] = qsd["name"][:80]
    try:
        thread = "".join(re.findall("[0-9]", qsd.get("thread", "")))
        r = _post(f"{API}/webhooks/{hook_id}/{token}?wait=true"
                  + (f"&thread_id={thread}" if thread else ""), {},
                  payload, attach)
    except web.RequestException as e:
        log.warning("Discord: could not connect (%s)", _why(e))
        return False
    if 200 <= r.status_code < 300:
        no = answers.refused(r, _failed)
        if no:
            log.warning("Discord: %s", services.cause(no))
        return not no
    code, msg = _error(r)
    if code == UNKNOWN_WEBHOOK or r.status_code == 401:
        log.warning("Discord: the webhook no longer exists or the URL is "
                    "wrong; copy it again from the channel's Integrations "
                    "settings (error=%d)", r.status_code)
    else:
        log.warning("Discord: error=%d: %s", r.status_code,
                    services.cause("thread")
                    if code == NEEDS_THREAD else msg or "error")
    return False


def bot_info(token: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """The bot's application (id, owner), or (None, reason)."""
    try:
        r = web.get(f"{API}/applications/@me", timeout=TIMEOUT,
                         headers={"Authorization": f"Bot {token}",
                                  "User-Agent": USER_AGENT})
    except web.RequestException as e:
        return None, i18n.t("srv.set.discord.lost", why=_why(e))
    if r.status_code == 401:
        return None, i18n.t("srv.set.discord.refused")
    if r.status_code != 200:
        return None, i18n.t("srv.set.discord.http", code=r.status_code,
                            why=_error(r)[1])
    try:
        app = r.json()
    except ValueError:
        return None, i18n.t("srv.set.discord.odd")
    if not isinstance(app, dict) or "id" not in app:
        return None, i18n.t("srv.set.discord.no_app")
    return app, ""


def owner_id(app: Dict[str, Any]) -> str:
    """The user who made the bot (a team's owner, for a team's bot)."""
    team = app.get("team") or {}
    if team.get("owner_user_id"):
        return str(team["owner_user_id"])
    return str((app.get("owner") or {}).get("id") or "")


def bot_servers(token: str) -> Optional[int]:
    """How many servers the bot is in (None if unknown)."""
    try:
        r = web.get(f"{API}/users/@me/guilds", timeout=TIMEOUT,
                         headers={"Authorization": f"Bot {token}",
                                  "User-Agent": USER_AGENT})
        return len(r.json()) if r.status_code == 200 else None
    except (web.RequestException, ValueError, TypeError):
        return None


def invite_url(app_id: str) -> str:
    return (f"https://discord.com/oauth2/authorize?client_id={app_id}"
            "&scope=bot&permissions=0")


@sending.sender("discorddm", stay=True)
def send_dm(body: str, title: str, notify_type: Any, attach: Any,
            meta: Dict[str, Any]) -> bool:
    token = meta["user"]
    user_id = meta["host"]
    auth = {"Authorization": f"Bot {token}"}
    try:
        channel = _dm_channels.get((token, user_id))
        if channel is None:
            r = web.post(f"{API}/users/@me/channels", timeout=TIMEOUT,
                         harmless=True,
                              headers=dict(auth, **{"User-Agent": USER_AGENT}),
                              json={"recipient_id": user_id})
            if not 200 <= r.status_code < 300:
                code, msg = _error(r)
                if r.status_code == 401:
                    log.warning("Discord: the bot token is wrong or was "
                                "reset; copy a new one from the Developer "
                                "Portal (Bot > Reset Token) (error=401)")
                else:
                    log.warning("Discord: could not open the DM: error=%d, %s",
                                r.status_code, msg or "error")
                return False
            # (nothing was sent yet, and without it nothing can be)
            channel = _id(r)
            if not channel:
                log.warning("Discord: %s", services.cause(
                    answers.refused(r, _failed) or "odd"))
                return False
            _dm_channels[(token, user_id)] = channel
        r = _post(f"{API}/channels/{channel}/messages", auth,
                  _payload(body, title, notify_type, meta["qsd"]),
                  attach)
    except (web.RequestException, KeyError, ValueError) as e:
        log.warning("Discord: could not send (%s)", _why(e))
        return False
    if 200 <= r.status_code < 300:
        no = answers.refused(r, _failed)
        if no:
            log.warning("Discord: %s", services.cause(no))
        return not no
    code, msg = _error(r)
    if code == CANNOT_DM:
        app, _ = bot_info(token)
        how = (f" Add the bot to a server you are in: "
               f"{invite_url(app['id'])}" if app else "")
        log.warning("Discord: the bot can't message you. Discord only "
                    "allows it when you and the bot share a server, and "
                    "your Privacy settings allow DMs from members of that "
                    "server.%s (error=%d)", how, r.status_code)
    else:
        log.warning("Discord: error=%d, %s", r.status_code, msg or "error")
    return False
