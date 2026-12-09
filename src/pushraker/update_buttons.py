# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Update buttons in the Software updates notification on Discord.

With Discord as the push service, the Software updates notification goes
out as a card (Discord's Components V2 layout): each entry with an Update
button beside it, the ones Moonraker would refuse with why, and an "Open
<printer> in browser" button. There is deliberately no remote "update
all": one entry per click.

How a button works depends on how pushraker sends to Discord:

  Discord DM (the user's own bot): real buttons. Discord delivers a click
    to the bot over its Gateway, a websocket the printer opens to Discord
    (outbound only: no port to forward), and only while a card with
    buttons is out. Only the DM's recipient, the bot's owner and the users
    in update_allowed_users may click; anyone else gets a private "not
    allowed" reply. A click asks to confirm, then runs the update through
    Moonraker's update manager and edits the card with the result. Updates
    are refused while printing.

  Discord channel (a webhook): Discord gives webhooks no clicks, so the
    buttons are links to the update page Moonraker serves
    (/server/pushraker/updates_page, at the printer URL), which asks to
    confirm and runs the update in the browser. They only work where the
    printer is reachable (at home, or over a VPN).

Updating Moonraker (or the OS) restarts it: the running update is kept in
the Software updates state file, and when Moonraker is back its version
says how it went and the card is edited with the result.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import re
import secrets
import time
import urllib.parse
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import compat
from . import updates as updmod

API = "https://discord.com/api/v10"
GATEWAY = "wss://gateway.discord.gg"
USER_AGENT = "DiscordBot (https://github.com/noon92/pushraker, 1)"
TIMEOUT = (10., 30.)
PAGE_ENDPOINT = "/server/pushraker/updates_page"
# Discord's limits (a Components V2 message holds 40 components: each
# entry with its button takes 3)
BUTTONS_PER_ROW = 5
SECTIONS_MAX = 10
LABEL_MAX = 80
TEXT_MAX = 4096
COMPONENTS_V2 = 1 << 15
SEPARATOR = {"type": 14, "divider": True, "spacing": 1}
COLOR = 0x3498DB
COLOR_DONE = 0x24743A
COLOR_FAIL = 0xB02626
# Interaction callback types and flags
UPDATE_MESSAGE = 7
REPLY = 4
EPHEMERAL = 1 << 6
# Gateway close codes that mean "don't come back with this token"
FATAL_CLOSE = {4004: "the bot token is wrong or was reset",
               4010: "invalid shard", 4011: "sharding required",
               4012: "invalid API version", 4013: "invalid intents",
               4014: "disallowed intents"}
RX_ID = re.compile(r"\d{15,22}")
# After Moonraker restarts with an update still running: how long to wait
# for the update manager
RESUME_WAIT = 300.


# ---- the card (pure) -----------------------------------------------------

def _td(text: str) -> Dict[str, Any]:
    """A Components V2 text display."""
    return {"type": 10, "content": text}


def _row(buttons: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"type": 1, "components": buttons[:BUTTONS_PER_ROW]}


def label(text: str) -> str:
    return text if len(text) <= LABEL_MAX else text[:LABEL_MAX - 1] + "…"


def escape(text: str) -> str:
    for c in "\\*_~`|>[]#":
        text = text.replace(c, "\\" + c)
    return text


def version_text(item: Dict[str, Any], limit: int = 300) -> str:
    """An entry's version text; its "(+3 commits)" (or the whole text,
    with no commit count) links what the update changes when GitHub has
    it (the item's url, pushraker.updates.changes_url)."""
    text = str(item["text"])[:limit]
    url = str(item.get("url") or "")
    if not url.startswith("https://"):
        return escape(text)
    m = re.search(r"\(\+\d+ commits?\)$", text)
    head, part = (text[:m.start()], m.group(0)) if m else ("", text)
    return escape(head) + \
        f"[{escape(part)}]({url.replace(')', '%29').replace(' ', '%20')})"


def page_link(page: str, name: str) -> str:
    sep = "&" if "?" in page else "?"
    return f"{page}{sep}name={urllib.parse.quote(name, safe='')}"


def key_of(token: str) -> str:
    """A bot, without its token (kept in the state file)."""
    return hashlib.sha256(token.encode()).hexdigest()[:12]


def card(notice: Dict[str, Any], mode: str, *, printer: str, pid: str,
         web: str = "", page: str = "", confirm: Optional[str] = None,
         progress: Optional[List[str]] = None,
         done: Optional[bool] = None) -> Dict[str, Any]:
    """The message, as one card: a container with the color bar, each
    entry a section with its button beside it, and a link to the
    printer's web page at the bottom.

    mode: bot (buttons the bot answers), link (link buttons to the update
    page), none (no update buttons), text (an embed with the links in its
    text, for a webhook that refuses the card). confirm: the entry being
    confirmed; progress: the lines of an update running (done None) or
    finished (done True/False)."""
    if mode == "text":
        return card_text(notice, printer=printer, web=web, page=page)
    items = notice.get("items") or []
    problems = notice.get("problems") or []
    nonce = notice.get("nonce", "")
    running = progress is not None and done is None
    n = len(items)
    title = f"⬆️ {escape(printer)}: {n} update{'s' if n != 1 else ''}"
    color = COLOR
    if running:
        title = f"⏳ {escape(printer)}: updating…"
    elif progress is not None:
        title = f"✅ {escape(printer)}: updated" if done \
            else f"⚠️ {escape(printer)}: update failed"
        color = COLOR_DONE if done else COLOR_FAIL
    inner: List[Dict[str, Any]] = [_td(f"### {title}")]
    if progress:
        inner.append(_td("\n".join(progress)))
    if confirm is not None:
        i = items[int(confirm)]
        inner.append(_td(
            f"Update **{escape(i['name'])}** on {escape(printer)}?\n"
            f"{escape(i['text'])}"
            + ("\nMoonraker or the printer will restart."
               if updmod.order(i) >= 3 else "")))
        inner.append(_row([
            {"type": 2, "style": 3,
             "label": label(f"Yes, update {i['name']}"),
             "custom_id": f"pru:{pid}:{nonce}:y:{confirm}"},
            {"type": 2, "style": 2, "label": "Cancel",
             "custom_id": f"pru:{pid}:{nonce}:n:-"}]))
    elif items and not running:
        if progress is not None:
            inner.append(SEPARATOR)
            inner.append(_td("**Still available:**"))
        shown = items[:SECTIONS_MAX]
        for idx, i in enumerate(shown):
            body = _td(f"**{escape(i['name'])}**\n{version_text(i)}")
            button = _button(mode, i, idx, pid, nonce, page)
            inner.append({"type": 9, "components": [body],
                          "accessory": button} if button else body)
        if n > len(shown):
            inner.append(_td(f"…and {n - len(shown)} more in the web "
                             "page"))
    if problems and not running:
        inner.append(_td("\n".join(
            f"⚠️ **{escape(p['name'])}**  {escape(p['text'])}: "
            f"{escape(p['why'])}, update it by hand"
            for p in problems[:10])[:1000]))
    inner.append(SEPARATOR)
    inner.append(_td(f"-# {escape(printer)} · <t:{int(time.time())}:f>"))
    if web and not running and confirm is None:
        inner.append(_row([{"type": 2, "style": 5,
                            "label": label(f"Open {printer} in browser"),
                            "url": web}]))
    return {"flags": COMPONENTS_V2,
            "components": [{"type": 17, "accent_color": color,
                            "components": inner}],
            "allowed_mentions": {"parse": []}}


def _button(mode: str, item: Dict[str, Any], idx: int, pid: str,
            nonce: str, page: str) -> Optional[Dict[str, Any]]:
    if mode == "bot":
        return {"type": 2, "style": 1, "label": "Update",
                "custom_id": f"pru:{pid}:{nonce}:u:{idx}"}
    if mode == "link" and page:
        return {"type": 2, "style": 5, "label": "Update",
                "url": page_link(page, item["name"])}
    return None


def card_text(notice: Dict[str, Any], *, printer: str, web: str = "",
              page: str = "") -> Dict[str, Any]:
    """The plain embed: each entry with an update link (to the update
    page) in its text."""
    items = notice.get("items") or []
    lines = [f"**{escape(i['name'])}**  {version_text(i)}"
             + (f"  [update]({page_link(page, i['name'])})" if page else "")
             for i in items]
    lines += [f"⚠️ **{escape(p['name'])}**  {escape(p['text'])}: "
              f"{escape(p['why'])}, update it by hand"
              for p in notice.get("problems") or []]
    if web:
        lines.append(f"[Open {escape(printer)} in browser]({web})")
    n = len(items)
    return {"embeds": [{
        "title": f"⬆️ {printer}: {n} update{'s' if n != 1 else ''}",
        "description": "\n".join(lines)[:TEXT_MAX] or "-",
        "color": COLOR}],
        "allowed_mentions": {"parse": []}}


def parse_click(custom_id: str) -> Optional[Tuple[str, str, str, str]]:
    """(printer, nonce, act, which) from a button's custom_id
    (pru:<printer>:<nonce>:<u|y|n>:<index or ->), None if it isn't ours."""
    parts = str(custom_id or "").split(":")
    if len(parts) != 5 or parts[0] != "pru":
        return None
    return parts[1], parts[2], parts[3], parts[4]


# ---- the buttons at work -------------------------------------------------

class UpdateButtons:
    """The bot's side of the cards: which Gateway to keep open, the
    clicks, the updates they start. `owner` is the pushraker component;
    the state (the card out, the update running) is kept in its Software
    updates file."""

    def __init__(self, owner: Any) -> None:
        self.owner = owner
        self.gateways: Dict[str, Gateway] = {}
        self._owners: Dict[str, str] = {}
        self.running = False

    # -- what the component knows --

    @property
    def state(self) -> Dict[str, Any]:
        return self.owner._updates_state

    def save(self) -> None:
        self.owner._updates_write()

    def pid(self) -> str:
        """This printer, in the buttons' IDs (one bot may serve several
        printers)."""
        if not self.state.get("printer"):
            self.state["printer"] = secrets.token_hex(3)
            self.save()
        return self.state["printer"]

    def on(self) -> bool:
        return bool(self.owner.update_buttons)

    def bot(self) -> Optional[Dict[str, str]]:
        """The bot of the Discord DM push service: token, key, DM user."""
        s = self.owner.settings or {}
        if s.get("provider") != "discord_dm" or not s.get("secret"):
            return None
        return {"token": s["secret"], "key": key_of(s["secret"]),
                "user": str(s.get("discord_user") or "")}

    def printer(self) -> str:
        return str(self.owner.name or "Printer")

    def web(self) -> str:
        url = str((self.owner.settings or {}).get("printer_url") or "")
        return url if url.startswith(("http://", "https://")) else ""

    def page(self) -> str:
        """The update page, at the printer URL (Mainsail's and Fluidd's
        nginx pass /server/ on to Moonraker)."""
        web = self.web()
        return web.rstrip("/") + PAGE_ENDPOINT if web else ""

    def builder(self, notice: Dict[str, Any]) -> Callable[[str], Dict[str, Any]]:
        def build(mode: str) -> Dict[str, Any]:
            return card(notice, mode, printer=self.printer(), pid=self.pid(),
                        web=self.web(), page=self.page())
        return build

    def notice(self, updates: List[Dict[str, Any]],
               problems: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {"nonce": secrets.token_hex(4), "items": updates,
                "problems": problems, "messages": [], "sent": time.time()}

    def sent(self, notice: Dict[str, Any],
             messages: List[Dict[str, str]]) -> None:
        """The card went out: the bot's messages to answer for (the
        previous card's buttons are out of date from now on)."""
        b = self.bot()
        notice["messages"] = [dict(m, bot=b["key"]) for m in messages] \
            if b else []
        self.state["notice"] = notice
        self.save()
        self.reconcile()

    def up_to_date(self) -> None:
        if self.state.get("notice"):
            self.state["notice"] = None
            self.save()
        self.reconcile()

    # -- Discord REST --

    async def _http(self, method: str, url: str,
                    headers: Optional[Dict[str, str]] = None,
                    body: Optional[Dict[str, Any]] = None
                    ) -> Tuple[int, Any]:
        import requests

        def go() -> Tuple[int, Any]:
            try:
                r = requests.request(
                    method, url, json=body, timeout=TIMEOUT,
                    headers=dict(headers or {}, **{"User-Agent": USER_AGENT}))
            except requests.RequestException as e:
                return 0, type(e).__name__
            try:
                return r.status_code, r.json() if r.content else None
            except ValueError:
                return r.status_code, (r.text or "")[:200]
        return await self.owner.eventloop.run_in_thread(go)

    async def _discord(self, method: str, path: str, token: str,
                       body: Optional[Dict[str, Any]] = None
                       ) -> Optional[Dict[str, Any]]:
        code, data = await self._http(
            method, API + path, {"Authorization": f"Bot {token}"}, body)
        if 200 <= code < 300:
            return data if isinstance(data, dict) else {}
        msg = data.get("message") if isinstance(data, dict) else data
        logging.warning("[pushraker] update buttons: Discord %s %s: HTTP "
                        "%s %s", method, path.split("/")[1], code, msg)
        return None

    async def _bot_owner(self, b: Dict[str, str]) -> str:
        if b["key"] not in self._owners:
            app = await self._discord("GET", "/applications/@me", b["token"])
            team = (app or {}).get("team") or {}
            owner = str(team.get("owner_user_id")
                        or ((app or {}).get("owner") or {}).get("id") or "")
            if not owner:
                return ""
            self._owners[b["key"]] = owner
        return self._owners[b["key"]]

    async def allowed(self, b: Dict[str, str]) -> set:
        """Who may start an update: the DM's recipient, the bot's owner,
        update_allowed_users."""
        out = set(self.owner.update_allowed or ())
        if b.get("user"):
            out.add(b["user"])
        owner = await self._bot_owner(b)
        if owner:
            out.add(owner)
        return out

    # -- the Gateway --

    def reconcile(self) -> None:
        """A Gateway open while the bot has a card with buttons out (or an
        update running); closed otherwise."""
        want: Dict[str, str] = {}
        b = self.bot()
        if b and self.on():
            refs = list((self.state.get("notice") or {}).get("messages")
                        or [])
            q = self.state.get("queue")
            if q and q.get("message"):
                refs.append(q["message"])
            if any(r.get("bot") == b["key"] for r in refs):
                want[b["key"]] = b["token"]
        for k in list(self.gateways):
            if k not in want or self.gateways[k].token != want[k]:
                self.gateways.pop(k).stop()
        for k, token in want.items():
            if k not in self.gateways:
                gw = Gateway(self, k, token)
                self.gateways[k] = gw
                self.owner._spawn(gw.run())

    def stop(self) -> None:
        for gw in self.gateways.values():
            gw.stop()
        self.gateways.clear()

    async def _respond(self, d: Dict[str, Any], kind: int,
                       data: Dict[str, Any]) -> None:
        url = f"{API}/interactions/{d['id']}/{d['token']}/callback"
        code, body = await self._http("POST", url, None,
                                      {"type": kind, "data": data})
        if code not in (200, 204):
            logging.warning("[pushraker] update buttons: interaction "
                            "reply: HTTP %s %s", code, body)

    async def _say(self, d: Dict[str, Any], text: str) -> None:
        await self._respond(d, REPLY, {"content": text, "flags": EPHEMERAL,
                                       "allowed_mentions": {"parse": []}})

    def _card(self, notice: Dict[str, Any], **kw: Any) -> Dict[str, Any]:
        return card(notice, "bot", printer=self.printer(), pid=self.pid(),
                    web=self.web(), page=self.page(), **kw)

    async def on_interaction(self, gw: "Gateway", d: Dict[str, Any]) -> None:
        """A button click (INTERACTION_CREATE of a message component)."""
        if d.get("type") != 3:
            return
        click = parse_click((d.get("data") or {}).get("custom_id"))
        if click is None:
            return
        pid, nonce, act, which = click
        if pid != self.state.get("printer"):
            return              # another printer's card (the same bot)
        user = (d.get("member") or {}).get("user") or d.get("user") or {}
        uid = str(user.get("id") or "")
        b = self.bot()
        if b is None or b["key"] != gw.key or \
                uid not in await self.allowed(b):
            logging.info("[pushraker] update buttons: click from user %s "
                         "refused", uid)
            await self._say(d, "Only the printer's owner can start "
                               "updates.")
            return
        notice = self.state.get("notice") or {}
        if nonce != notice.get("nonce"):
            await self._say(d, "This update notice is out of date: use the "
                               "newest one.")
            return
        items = notice.get("items") or []
        if which != "-" and not (which.isdigit() and int(which) < len(items)):
            await self._say(d, "Unknown update.")
            return
        if act == "n":
            await self._respond(d, UPDATE_MESSAGE, self._card(notice))
            return
        if self.running or self.state.get("queue"):
            await self._say(d, "An update is already running.")
            return
        if act == "u":
            await self._respond(d, UPDATE_MESSAGE,
                                self._card(notice, confirm=which))
            return
        if act != "y":
            return
        if self.owner._busy():
            await self._say(d, "The printer is printing: updates are "
                               "refused until the print job is over.")
            return
        name = items[int(which)]["name"]
        ref = {"bot": gw.key, "channel": str(d.get("channel_id") or ""),
               "message": str((d.get("message") or {}).get("id") or "")}
        self.state["queue"] = {"names": [name], "results": [],
                               "current": None, "message": ref,
                               "user": uid}
        self.save()
        await self._respond(d, UPDATE_MESSAGE, self._card(
            notice, progress=[f"⏳ {escape(name)}"]))
        logging.info("[pushraker] update buttons: user %s started the "
                     "update of %s", uid, name)
        self.owner._spawn(self.run_queue())

    # -- running the update --

    async def resume(self) -> None:
        """Moonraker started with an update still in the state file (its
        own update, or the OS's, restarted it)."""
        if not self.state.get("queue"):
            self.reconcile()
            return
        deadline = time.time() + RESUME_WAIT
        # The settings (the bot) are read after the component starts
        while time.time() < deadline and not self.owner.settings:
            await asyncio.sleep(1.)
        while time.time() < deadline and compat.update_busy(
                self.owner.server):
            await asyncio.sleep(5.)
        logging.info("[pushraker] update buttons: carrying on after a "
                     "restart")
        await self.run_queue()

    async def run_queue(self) -> None:
        if self.running:
            return
        self.running = True
        try:
            await self._run_queue()
        finally:
            self.running = False

    async def _result(self, name: str, error: str = "") -> Tuple[bool, str]:
        if error:
            return False, f"❌ **{escape(name)}**: {escape(error)[:300]}"
        vinfo = await compat.update_status(self.owner.server, refresh=False)
        info = (vinfo or {}).get(name)
        if not isinstance(info, dict):
            return True, f"✅ **{escape(name)}** done"
        left, problems = updmod.pending({name: info})
        if not left and not problems:
            v = str(info.get("version") or "")
            if name == "system" or not v:
                return True, f"✅ **{escape(name)}** updated"
            return True, f"✅ **{escape(name)}** {escape(v)}"
        still = (left or problems)[0]["text"]
        return False, f"⚠️ **{escape(name)}** still {escape(still)}"

    async def _run_queue(self) -> None:
        q = self.state.get("queue")
        if not q:
            return
        notice = self.state.get("notice") or {}
        if q.get("current"):
            # It was running when Moonraker went away: its version says
            # how it went
            name = q["current"]
            ok, line = await self._result(name)
            q["results"].append({"name": name, "ok": ok, "line": line})
            q["current"] = None
            self.save()
        while q["names"]:
            name = q["names"].pop(0)
            if self.owner._busy():
                q["results"].append({
                    "name": name, "ok": False,
                    "line": f"⏸️ **{escape(name)}** skipped: printing"})
                continue
            q["current"] = name
            self.save()
            await self._edit(q.get("message"), self._card(
                notice, progress=[r["line"] for r in q["results"]]
                + [f"⏳ **{escape(name)}** updating…"]))
            error = ""
            try:
                await compat.update_upgrade(self.owner.server, name)
            except Exception as e:
                error = str(e) or type(e).__name__
            ok, line = await self._result(name, error)
            q["results"].append({"name": name, "ok": ok, "line": line})
            q["current"] = None
            self.save()
            logging.info("[pushraker] update buttons: %s %s", name,
                         "updated" if ok else "failed")
        # Done: the card shows the results and what is still available,
        # with new buttons (a new nonce: the old ones are out of date)
        vinfo = await compat.update_status(self.owner.server, refresh=False)
        updates, problems = updmod.pending(vinfo or {},
                                           self.owner.update_ignore)
        new = self.notice(updates, problems)
        new["messages"] = [q["message"]] if q.get("message") else []
        self.state["notice"] = new if updates else None
        self.state["queue"] = None
        self.save()
        await self._edit(q.get("message"), self._card(
            new, progress=[r["line"] for r in q["results"]],
            done=all(r["ok"] for r in q["results"])))
        self.reconcile()

    async def _edit(self, ref: Optional[Dict[str, Any]],
                    payload: Dict[str, Any]) -> None:
        if not ref or not ref.get("channel") or not ref.get("message"):
            return
        b = self.bot()
        if b is None or b["key"] != ref.get("bot"):
            logging.info("[pushraker] update buttons: the bot that sent "
                         "the card is no longer set; card not edited")
            return
        await self._discord(
            "PATCH", f"/channels/{ref['channel']}/messages/{ref['message']}",
            b["token"], payload)


class FatalGateway(Exception):
    pass


class Gateway:
    """One bot's Discord Gateway session, for the button clicks
    (INTERACTION_CREATE comes with no intents)."""

    def __init__(self, owner: UpdateButtons, key: str, token: str) -> None:
        self.owner = owner
        self.key = key
        self.token = token
        self.seq: Optional[int] = None
        self.session: Optional[str] = None
        self.resume_url: Optional[str] = None
        self.acked = True
        self.ws: Any = None
        self.stopped = False
        self.state = "connecting"

    def stop(self) -> None:
        self.stopped = True
        if self.ws is not None:
            try:
                self.ws.close(1000)
            except Exception:
                pass

    async def run(self) -> None:
        backoff = 5.
        while not self.stopped:
            try:
                await self._session()
                backoff = 5.
            except FatalGateway as e:
                self.state = f"stopped: {e}"
                logging.warning("[pushraker] Discord Gateway: %s; the "
                                "update buttons won't answer until the "
                                "settings change", e)
                return
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.state = f"retrying: {type(e).__name__}"
                logging.info("[pushraker] Discord Gateway: %r; again in "
                             "%.0f s", e, backoff)
            if self.stopped:
                break
            await asyncio.sleep(backoff + random.random() * 2)
            backoff = min(backoff * 2, 300.)
        self.state = "closed"

    async def connect(self, url: str) -> Any:
        """The websocket (tornado's, as Moonraker's own)."""
        from tornado.httpclient import HTTPRequest
        from tornado.websocket import websocket_connect
        ca = None
        try:
            import certifi
            ca = certifi.where()
        except Exception:
            pass
        req = HTTPRequest(url, headers={"User-Agent": USER_AGENT},
                          ca_certs=ca, connect_timeout=20.,
                          request_timeout=30.)
        return await websocket_connect(req, max_message_size=16 << 20)

    def _send(self, op: int, d: Any) -> None:
        self.ws.write_message(json.dumps({"op": op, "d": d}))

    async def _session(self) -> None:
        base = self.resume_url if self.session else GATEWAY
        self.ws = await self.connect(f"{base}/?v=10&encoding=json")
        hb: Optional[asyncio.Future] = None
        try:
            hello = json.loads(await self.ws.read_message() or "{}")
            if hello.get("op") != 10:
                raise RuntimeError("no HELLO")
            interval = float(hello["d"]["heartbeat_interval"]) / 1000.
            if self.session:
                self._send(6, {"token": self.token,
                               "session_id": self.session, "seq": self.seq})
            else:
                self._send(2, {"token": self.token, "intents": 0,
                               "properties": {"os": "linux",
                                              "browser": "pushraker",
                                              "device": "pushraker"}})
            self.acked = True
            hb = asyncio.ensure_future(self._heartbeat(interval))
            while True:
                msg = await self.ws.read_message()
                if msg is None:
                    code = self.ws.close_code
                    if code in FATAL_CLOSE:
                        raise FatalGateway(FATAL_CLOSE[code])
                    if code in (4007, 4009):
                        self.session = None
                    self.state = f"reconnecting (close {code})"
                    return
                p = json.loads(msg)
                if p.get("s") is not None:
                    self.seq = p["s"]
                op = p.get("op")
                if op == 0:
                    t = p.get("t")
                    if t == "READY":
                        self.session = p["d"].get("session_id")
                        self.resume_url = p["d"].get("resume_gateway_url")
                        self.state = "connected"
                        logging.info("[pushraker] Discord Gateway "
                                     "connected: the update buttons answer")
                    elif t == "RESUMED":
                        self.state = "connected"
                    elif t == "INTERACTION_CREATE":
                        self.owner.owner._spawn(
                            self.owner.on_interaction(self, p["d"]))
                elif op == 1:
                    self._send(1, self.seq)
                elif op == 7:
                    self.state = "reconnecting"
                    return
                elif op == 9:
                    if not p.get("d"):
                        self.session = None
                    await asyncio.sleep(1 + random.random() * 4)
                    return
                elif op == 11:
                    self.acked = True
        finally:
            if hb is not None:
                hb.cancel()
            try:
                self.ws.close()
            except Exception:
                pass
            self.ws = None

    async def _heartbeat(self, interval: float) -> None:
        await asyncio.sleep(interval * random.random())
        while True:
            if not self.acked:
                # No ACK since the last beat: a dead connection
                self.ws.close(4000)
                return
            self.acked = False
            self._send(1, self.seq)
            await asyncio.sleep(interval)
