#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Slack, Matrix, Signal, Mattermost, Rocket.Chat, Home Assistant, Bark,
Pushbullet and "Other (Apprise address)" (services.py, servicesend.py),
against stand-ins on this computer that answer as each one's docs say.

  python3 tests/test_services.py
"""

import json
import logging
import os
import sys
import tempfile
import threading
import urllib.parse
from email import message_from_bytes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from pushraker import applite  # noqa: E402
LAZY = applite.install()
import apprise  # noqa: E402
from pushraker import component as pn  # noqa: E402
from pushraker import i18n, scrub, services, servicesend  # noqa: E402
from pushraker import settings as st  # noqa: E402

_passes = 0
_failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}" + (f": {detail}" if detail else ""))


# Obviously made up, in the shape each service gives them
KEYS = {"slack": "xoxb-0000000000-FAKEFAKEFAKE",
        "matrix": "syt_ZmFrZQ_FAKEFAKEFAKEFAKEFAKE_000000",
        "mattermost": "fakefakefakefakefakefake00",
        "rocketchat": "FAKEfakeFAKEfakeFAKEfakeFAKEfakeFAKEfake000",
        "homeassistant": "FAKE.fakeFAKEfakeFAKEfake.FAKEfake",
        "bark": "FAKEfakeFAKEfakeFAKE00", "pushbullet":
        "o.FAKEfakeFAKEfakeFAKEfake000000"}
GOT = []
# {(method, path's start): (status, answer)}: one answer changed
ODD = {}


class Fake(BaseHTTPRequestHandler):
    def _any(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        u = urllib.parse.urlsplit(self.path)
        kind = self.headers.get("Content-Type") or ""
        g = {"method": self.command, "path": urllib.parse.unquote(u.path),
             "q": dict(urllib.parse.parse_qsl(u.query)), "raw": raw,
             "h": {k.lower(): v for k, v in self.headers.items()},
             "json": {}, "form": {}, "file": None, "type": kind}
        if kind.startswith("application/json"):
            g["json"] = json.loads(raw or b"{}")
        elif kind.startswith("application/x-www-form"):
            g["form"] = dict(urllib.parse.parse_qsl(raw.decode()))
        elif kind.startswith("multipart/"):
            m = message_from_bytes(b"Content-Type: " + kind.encode()
                                   + b"\r\n\r\n" + raw)
            for part in m.get_payload():
                name = part.get_param("name", header="content-disposition")
                if part.get_filename():
                    g["file"] = (name, part.get_filename(),
                                 part.get_payload(decode=True))
                else:
                    g["form"][name] = part.get_payload(decode=True).decode()
        GOT.append(g)
        code, out = self.answer(g)
        for (method, start), new in ODD.items():
            if method == g["method"] and g["path"].startswith(start):
                code, out = new
        body = out if isinstance(out, bytes) else json.dumps(out).encode()
        self.send_response(code)
        if code in (301, 302, 307, 308):
            self.send_header("Location", "http://127.0.0.1:9/elsewhere")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    do_GET = do_POST = do_PUT = _any

    def log_message(self, *a):
        pass

    def answer(self, g):
        p, h = g["path"], g["h"]
        bearer = h.get("authorization", "")[len("Bearer "):]
        # Slack: always 200, ok or an error's name
        if p.startswith("/api/") and p[5:].partition(".")[0] in (
                "chat", "files"):
            if bearer != KEYS["slack"]:
                return 200, {"ok": False, "error": "invalid_auth"}
            if p.endswith("getUploadURLExternal"):
                if not g["form"].get("filename") or \
                        not g["form"].get("length"):
                    return 200, {"ok": False, "error": "invalid_arguments"}
                return 200, {"ok": True, "file_id": "F0FAKE",
                             "upload_url": BASE + "/slack-upload/1"}
            to = g["json"].get("channel") or g["json"].get("channel_id")
            if to != "C0123456789":
                return 200, {"ok": False, "error": "channel_not_found"}
            return 200, {"ok": True, "channel": to, "ts": "1700000000.1"}
        if p.startswith("/slack-upload/"):
            return 200, b"OK - 504"
        # Matrix
        if p.startswith("/_matrix/"):
            if bearer != KEYS["matrix"]:
                return 401, {"errcode": "M_UNKNOWN_TOKEN", "error": "no"}
            if "/join/" in p:
                room = p.split("/join/")[1]
                if room.startswith("#gone"):
                    return 404, {"errcode": "M_NOT_FOUND", "error": "no"}
                if room.startswith("!private"):
                    return 403, {"errcode": "M_FORBIDDEN", "error": "no"}
                return 200, {"room_id": "!r1:example.com"}
            if "/upload" in p:
                return 200, {"content_uri": "mxc://example.com/abc"}
            return 200, {"event_id": "$sent"}
        # Signal
        if p == "/v2/send":
            if g["json"].get("number") != "+15550000001":
                return 400, {"error": "User +15550000009 is not registered.\n"}
            return 201, {"timestamp": "1700000000000"}
        # Mattermost
        if p.startswith("/api/v4/"):
            if bearer != KEYS["mattermost"]:
                return 401, {"id": "x", "message": "Invalid token",
                             "status_code": 401}
            if g["method"] == "GET":
                return 200, {"id": p[-26:], "root_id": "",
                             "channel_id": "c" * 26}
            if p.endswith("/files"):
                return 201, {"file_infos": [{"id": "file1"}]}
            return 201, {"id": "post1"}
        # Rocket.Chat
        if p.startswith("/api/v1/"):
            if h.get("x-auth-token") != KEYS["rocketchat"] or \
                    h.get("x-user-id") != "FAKEUSER0000FAKE0":
                return 401, {"status": "error", "message":
                             "You must be logged in to do this."}
            if p.endswith("rooms.info"):
                if g["q"].get("roomName") == "gone":
                    return 400, {"success": False, "errorType":
                                 "error-room-not-found", "error": "no"}
                return 200, {"success": True, "room": {"_id": "RID1"}}
            if p.endswith("im.create"):
                return 200, {"success": True, "room": {"_id": "DM1"}}
            if "/rooms.media/" in p:
                return 200, {"success": True, "file": {"_id": "FID1"}}
            return 200, {"success": True, "message": {"_id": "M1"}}
        # Home Assistant
        if p.startswith("/api/services/") or "/media_source/" in p:
            if bearer != KEYS["homeassistant"]:
                return 401, b"401: Unauthorized"
            if "/media_source/" in p:
                return 200, {"media_content_id": "media-source://x"}
            if not p.endswith("/mobile_app_phone"):
                return 400, b"400: Bad Request"
            return 200, []
        # Bark
        if p == "/push":
            if g["json"].get("device_key") != KEYS["bark"]:
                return 400, {"code": 400, "message": "failed to get device "
                             "token: not found", "timestamp": 1}
            return 200, {"code": 200, "message": "success", "timestamp": 1}
        # Pushbullet
        if p.startswith("/v2/"):
            if h.get("access-token") != KEYS["pushbullet"]:
                return 401, {"error": {"code": "invalid_access_token",
                                       "message": "no"}}
            if p.endswith("upload-request"):
                return 200, {"upload_url": BASE + "/pb-upload", "file_name":
                             g["json"]["file_name"], "file_type":
                             g["json"]["file_type"],
                             "file_url": "https://dl.example.com/x.jpg"}
            return 200, {"iden": "x"}
        if p == "/pb-upload":
            return 204, b""
        return 404, b"<html>nothing</html>"


SRV = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=SRV.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{SRV.server_address[1]}"
# The two without a server of one's own: at the stand-in
services.PUBLIC = dict(services.PUBLIC, slack=BASE, pushbullet=BASE)
PIC = os.path.join(tempfile.mkdtemp(), "U1_50pct_Benchy.jpg")
with open(PIC, "wb") as f:
    f.write(b"\xff\xd8\xff\xe0" + b"\0" * 500 + b"\xff\xd9")
DATA = open(PIC, "rb").read()
WEB = "http://192.0.2.7/"
SAID = []


class Said(logging.Handler):
    def emit(self, record):
        SAID.append(record.getMessage())


logging.getLogger("apprise").addHandler(Said())
GOOD = {
    "slack": dict(service_channel="C0123456789"),
    "matrix": dict(service_server=BASE, service_channel="#p:example.com"),
    "signal": dict(service_server=BASE, service_user="+15550000001",
                   service_channel="+15550000002, group.ZmFrZWZha2U="),
    "mattermost": dict(service_server=BASE, service_channel="c" * 26),
    "rocketchat": dict(service_server=BASE, service_user="FAKEUSER0000FAKE0",
                       service_channel="#printer"),
    "homeassistant": dict(service_server=BASE,
                          service_channel="notify.mobile_app_phone"),
    "bark": dict(service_server=BASE), "pushbullet": {}}
ENV = st.Env()


def dest(kind, **more):
    d = st.new_destination(kind, "d1")
    d.update(GOOD.get(kind) or {}, secret=KEYS.get(kind, ""))
    d.update(more)
    return d


def made(d, prio="default", links=True):
    """The address the settings give for a destination."""
    s = dict(st.defaults("U1"), enabled=True, destinations=[d],
             printer_url="http://192.0.2.7" if links else "")
    v = st.view(s, d)
    return st.row_url(v, "complete", prio, ENV)


def go(kind, prio="default", pic=None, body=None, title="U1 <50%>",
       keep=False, **more):
    """(sent, why) of one notification, its text made as the component
    makes it."""
    GOT.clear()
    SAID.clear()
    if not keep:
        servicesend._rooms.clear()
    url = made(dest(kind, **more), prio)
    ap = apprise.Apprise()
    if not ap.add(url):
        return None, "address refused"
    text = services.escape_for(kind)(body or "a_b*c.gcode & <more>\nline 2")
    text = services.with_links(kind, text, [("Web UI", WEB)])
    ok = bool(ap.notify(title=title, body=text, attach=pic))
    return ok, pn.short_cause(list(SAID))


def t_send():
    print("Each service, as its docs say")
    for kind in services.TYPES:
        ok, why = go(kind)
        check(f"{kind}: text sent", ok is True, (why, GOT[-1:]))
        ok, why = go(kind, pic=PIC)
        check(f"{kind}: with a picture sent", ok is True, (why, GOT[-1:]))
        bad = {"signal": dict(service_user="+15550000009")}.get(
            kind, dict(secret=KEYS.get(kind, "")[:-1] + "9"))
        ok, why = go(kind, pic=PIC, **bad)
        check(f"{kind}: a wrong token is said, and not tried again",
              ok is False and services.is_final(why)
              and services.cause_text(why) == why, why)

    go("slack")
    m = GOT[-1]["json"]
    check("Slack: title in bold, &<> escaped, a named link", m["text"] ==
          "*U1 &lt;50%&gt;*\na_b*c.gcode &amp; &lt;more&gt;\nline 2\n\n"
          f"<{WEB}|Web UI>" and m["channel"] == "C0123456789", m)
    go("slack", prio="max", service_mention="here",
       service_channel="https://x.slack.com/archives/C0123456789/"
       "p1700000000123456")
    m = GOT[-1]["json"]
    check("...max mentions; a link to a message: in its thread",
          m["text"].startswith("<!here> *U1")
          and m["thread_ts"] == "1700000000.123456", m)
    check("...a link to an answer: its thread's first message",
          services.slack_channel(
              "https://x.slack.com/archives/C0123456789/p1700000000123456"
              "?thread_ts=1699999999.000100&cid=C0123456789")
          == ("C0123456789", "1699999999.000100"))
    go("slack", prio="high", service_mention="U0123456789")
    check("...a member by ID", "<@U0123456789> " in GOT[-1]["json"]["text"])
    go("slack", service_mention="here")
    check("...default priority mentions nobody",
          "<!here>" not in GOT[-1]["json"]["text"])
    go("slack", pic=PIC)
    check("...the picture in Slack's three steps, the text with it",
          [g["path"] for g in GOT] == [
              "/api/files.getUploadURLExternal", "/slack-upload/1",
              "/api/files.completeUploadExternal"]
          and GOT[1]["raw"] == DATA and GOT[1]["h"].get("authorization")
          is None and GOT[2]["json"]["files"][0]["id"] == "F0FAKE"
          and "line 2" in GOT[2]["json"]["initial_comment"],
          [g["path"] for g in GOT])

    go("matrix", pic=PIC)
    check("Matrix: joined, uploaded, text, picture", [
        g["path"].split("/v3/")[1].split("/m.room")[0] for g in GOT] == [
            "join/#p:example.com", "upload", "rooms/!r1:example.com/send",
            "rooms/!r1:example.com/send"], [g["path"] for g in GOT])
    t, i = GOT[2]["json"], GOT[3]["json"]
    check("...both kinds of text, the link in each", t["msgtype"] == "m.text"
          and t["formatted_body"].startswith("<b>U1 &lt;50%&gt;</b><br>a_b")
          and f'<a href="{WEB}">Web UI</a>' in t["formatted_body"]
          and t["body"] == "U1 <50%>\na_b*c.gcode & <more>\nline 2\n\n"
          f"Web UI: {WEB}" and i["msgtype"] == "m.image"
          and i["url"] == "mxc://example.com/abc", (t, i))
    go("matrix", prio="low", service_channel="https://matrix.to/#/!r1:"
       "example.com/$first?via=example.com")
    t = GOT[-1]["json"]
    check("...low is a notice; a link to a message: in its thread",
          t["msgtype"] == "m.notice" and t["m.relates_to"]["event_id"]
          == "$first" and t["m.relates_to"]["rel_type"] == "m.thread", t)

    go("signal", pic=PIC)
    m = GOT[-1]["json"]
    import base64
    check("Signal: both recipients, the picture, the address in the text",
          m["recipients"] == ["+15550000002", "group.ZmFrZWZha2U="]
          and base64.b64decode(m["base64_attachments"][0]) == DATA
          and m["message"].endswith(f"line 2\n\nWeb UI: {WEB}"), m)

    go("mattermost", prio="max", pic=PIC, service_mention="here")
    m = GOT[-1]["json"]
    check("Mattermost: Markdown escaped, link, mention, urgent, the file",
          m["message"].startswith("@here **U1 \\<50%\\>**\na\\_b\\*c")
          and f"[Web UI]({WEB})" in m["message"]
          and m["metadata"]["priority"]["priority"] == "urgent"
          and m["file_ids"] == ["file1"]
          and GOT[0]["file"][2] == DATA, m)
    go("mattermost", prio="max", service_channel="https://m.example.com/t/pl/"
       + "p" * 26)
    m = GOT[-1]["json"]
    check("...a link to a message: in its thread, no mark (refused there)",
          m["root_id"] == "p" * 26 and m["channel_id"] == "c" * 26
          and "metadata" not in m, m)

    go("rocketchat", pic=PIC, prio="high", service_mention="all")
    check("Rocket.Chat: the room by name, the picture, then the text with it",
          [g["path"].split("/v1/")[1] for g in GOT] == [
              "rooms.info", "rooms.media/RID1", "rooms.mediaConfirm/RID1/FID1"]
          and GOT[-1]["json"]["msg"].startswith("@all *U1"), GOT[-1])
    ODD[("POST", "/api/v1/rooms.media/")] = (404, b"")
    ok, why = go("rocketchat", pic=PIC)
    ODD.clear()
    check("...an older server: rooms.upload", ok and GOT[-1]["path"].endswith(
        "rooms.upload/RID1") and GOT[-1]["file"][2] == DATA
        and "line 2" in GOT[-1]["form"]["msg"], GOT[-1])
    go("rocketchat")
    ODD[("POST", "/api/v1/chat.postMessage")] = (400, {
        "success": False, "error": "[invalid-channel]",
        "errorType": "invalid-channel"})
    ok, why = go("rocketchat", keep=True)
    ODD.clear()
    asked = [g["path"] for g in GOT if "rooms.info" in g["path"]]
    check("...a channel deleted and made again: its old room is refused",
          not ok and not asked, (why, asked))
    ok, why = go("rocketchat", keep=True)
    check("...then its new room is asked for", ok and any(
        "rooms.info" in g["path"] for g in GOT), why)
    go("rocketchat", service_channel="@robin")
    check("...a direct message", GOT[-1]["json"]["roomId"] == "DM1")
    go("rocketchat", service_channel="https://r.example.com/channel/printer"
       "?msg=AbC123")
    check("...a link to a message: in its thread",
          GOT[-1]["json"]["tmid"] == "AbC123"
          and GOT[0]["q"] == {"roomName": "printer"}, GOT[-1])

    go("homeassistant", prio="max", pic=PIC)
    m = GOT[-1]["json"]
    check("Home Assistant: picture in its media folder, buttons, priority",
          GOT[-1]["path"] == "/api/services/notify/mobile_app_phone"
          and GOT[0]["file"][2] == DATA and m["data"]["image"]
          == "/media/local/" + GOT[0]["file"][1]
          and m["data"]["actions"][0] == {
              "action": "URI", "title": "Web UI", "uri": WEB}
          and m["data"]["ttl"] == 0 and m["data"]["importance"] == "max"
          and m["data"]["push"]["interruption-level"] == "time-sensitive"
          and WEB not in m["message"], m)
    names = set()
    for _ in range(services_pictures() + 3):
        go("homeassistant", pic=PIC)
        names.add(GOT[0]["file"][1])
    check("...a few names used in turn: its folder doesn't fill",
          len(names) == services_pictures(), names)

    go("bark", prio="high", pic=PIC)
    m = GOT[-1]["json"]
    check("Bark: level, group, one address to open, no picture",
          m["level"] == "timeSensitive" and m["group"] == "U1"
          and m["url"] == WEB and len(GOT) == 1, m)
    go("pushbullet", pic=PIC)
    check("Pushbullet: a file with the title in its text",
          GOT[1]["file"][2] == DATA and GOT[1]["h"].get("access-token")
          is None and GOT[2]["json"]["type"] == "file"
          and GOT[2]["json"]["body"].startswith("U1 <50%>\na_b"), GOT[2])


def services_pictures():
    return servicesend.HA_PICTURES


def t_failures():
    print("What fails, in plain words")

    def with_odd(where, answer, kind, **kw):
        ODD[where] = answer
        try:
            return go(kind, **kw)
        finally:
            ODD.clear()
    en = {n: i18n.t(k, "en") for n, k in services.CAUSES.items()}
    for kind, kw, name in (
            ("slack", dict(service_channel="C0000000000"), "channel"),
            ("matrix", dict(service_channel="#gone:example.com"), "channel"),
            ("matrix", dict(service_channel="!private:example.com"),
             "invite"),
            ("rocketchat", dict(service_channel="#gone"), "channel"),
            ("homeassistant", dict(service_channel="mobile_app_other"),
             "action"),
            ("bark", dict(secret="FAKEother0000"), "device")):
        ok, why = go(kind, **kw)
        check(f"{kind}: {name}", ok is False and why == en[name], why)
    # No permission for files: the text at once, without the picture
    ok, why = with_odd(("POST", "/api/files.getUpload"), (200, {
        "ok": False, "error": "missing_scope"}), "slack", pic=PIC)
    check("Slack without files:write: the text at once, and the history "
          "knows it had no picture", ok is True
          and GOT[-1]["path"].endswith("postMessage")
          and i18n.t("srv.cmp.no_image") in GOT[-1]["json"]["text"]
          and services.no_picture(SAID), (why, SAID))
    ok, why = with_odd(("POST", "/api/media_source"), (401, b"401"),
                       "homeassistant", pic=PIC)
    check("Home Assistant, not an administrator's token: the text at once",
          ok is True and "image" not in GOT[-1]["json"]["data"]
          and services.no_picture(SAID), (why, GOT[-1]))
    ok, why = with_odd(("POST", "/_matrix/media"), (413, {
        "errcode": "M_TOO_LARGE", "error": "x"}), "matrix", pic=PIC)
    check("Matrix, picture too large: the text at once", ok is True
          and services.no_picture(SAID) and len(
              [g for g in GOT if "/send/" in g["path"]]) == 1, SAID)
    ok, why = with_odd(("POST", "/api/files.getUpload"), (503, b"x"),
                       "slack", pic=PIC)
    check("...but a server that is down for a moment: tried again, with "
          "the picture", ok is False and len(GOT) == 1
          and why.startswith("503"), (why, len(GOT)))
    ODD[("POST", "/api/v4/posts")] = (403, {"message": "no", "id": "x"})
    ok, why = go("mattermost", prio="high")
    ODD.clear()
    check("Mattermost that refuses the priority: once more without it",
          len(GOT) == 2 and "metadata" in GOT[0]["json"]
          and "metadata" not in GOT[1]["json"] and why == en["join"], why)
    for kind, where in (
            ("slack", "/api/chat"), ("matrix", "/_matrix/client"),
            ("signal", "/v2/send"), ("mattermost", "/api/v4/posts"),
            ("rocketchat", "/api/v1/chat"), ("bark", "/push"),
            ("homeassistant", "/api/services"), ("pushbullet", "/v2/")):
        ok, why = with_odd(("POST", where), (302, b""), kind)
        sent_on = [g for g in GOT if "elsewhere" in g["path"]]
        check(f"{kind}: a server that sends elsewhere never gets the token "
              "passed on", ok is False and why == en["moved"]
              and not sent_on, why)
        ok, why = with_odd(("POST", where), (429, {}), kind)
        check(f"{kind}: asked to wait: tried again", ok is False
              and why == en["busy"] and not services.is_final(why), why)
        ok, why = with_odd(("POST", where), (200, b"<html>hello</html>"),
                           kind)
        check(f"{kind}: another program at the address",
              kind == "signal" or ok is False and why == en["odd"], why)
    ok, why = go("matrix", service_server="http://127.0.0.1:9")
    check("nothing at the address: in words Pushraker already has",
          ok is False and pn.CAUSE_KEYS.get(why), why)
    logs = []
    for kind in services.TYPES:
        for kw in ({}, dict(service_server="http://127.0.0.1:9")):
            go(kind, pic=PIC, **kw)
            logs += [x for x in SAID]
        with_odd(("POST", "/"), (500, {"error": "x"}), kind)
        logs += SAID
    text = "\n".join(logs)
    check("no token and no address in what is logged", not any(
        k in text for k in KEYS.values()) and "127.0.0.1" not in text
        and "+1555" not in text, text[:600])


def t_other():
    print("Other (Apprise address)")

    def why(address):
        return services.check_address(address)
    check("an address Apprise knows", why("ntfys://ntfy.example.com/topic")
          == "", why("ntfys://ntfy.example.com/topic"))
    before = applite.state()
    for a in ("https://hooks.example.com/x", "just words", "", "slack"):
        check(f"{a!r}: how one looks is said",
              why(a) == i18n.t("srv.svc.other.shape"), why(a))
    said = why("nosuchservice://token/x")
    check("a service this Apprise hasn't: said, with its version",
          "nosuchservice://" in said and apprise.__version__ in said, said)
    check("...and Pushraker's own kinds aren't Apprise's",
          "psvc://" in why("psvc://x/slack?at=http://x"))
    check("...nor what would show on the printer itself",
          "dbus://" in why("dbus://"), why("dbus://"))
    check("nothing loaded for any of that", applite.state() == before,
          (before, applite.state()))
    check("a part missing: said", "tgram://" in why("tgram://nope"),
          why("tgram://nope"))
    if LAZY:
        got = applite.state()
        check("only the services asked about are loaded", not got["all"]
              and set(got["loaded"]) <= {"ntfy", "telegram"}, got)
    host = BASE[len("http://"):]
    d = dest("apprise", secret=f"ntfy://{host}/topic")
    url = made(d)
    check("its address, and nothing of Pushraker's ntfy in it",
          url.startswith(f"ntfy://{host}/topic?")
          and "actions" not in url and services.kind_of(url) == "apprise"
          and st.with_topic(url, "other") is None
          and st.with_buttons(url, [("ui", "Web UI", WEB)]) == url, url)
    check("one that says how it divides long texts keeps that", "split" not in
          made(dest("apprise", secret=f"ntfy://{host}/t?overflow=truncate")))


def t_component():
    print("Through the component")
    s = dict(st.defaults("U1"), enabled=True, printer_url="http://192.0.2.7")
    s["destinations"] = [dict(dest(k), id=f"d{i}", name=k) for i, k in
                         enumerate(services.TYPES)]
    s["destinations"].append(dict(dest("apprise"), id="d9", name="else",
                                  secret="ntfy://127.0.0.1:1/topic"))
    opts = st.render_options(s, ENV)
    kinds = [x.split(",", 1) for x in opts["complete"].split("\n")]
    names = [services.kind_of(u.strip()) for _, u in kinds]
    check("each destination's address, its type known from it",
          names == list(services.TYPES) + ["apprise"], names)
    check("the links for the texts are handed on", "buttons" in opts)
    for kind in services.TYPES + (services.OTHER,):
        check(f"{kind}: named in the console", kind in pn.CHANNEL_NAMES)
    loc = pn.Destination("slack", apprise.Apprise(), False)
    loc.ap.add(made(dest("slack")).replace(
        "://" + BASE[7:], "://slack.com"))
    check("Slack isn't on the home network (it waits for the internet)",
          pn.dest_is_local(loc) is False)
    loc = pn.Destination("signal", apprise.Apprise(), False)
    loc.ap.add(made(dest("signal")))
    check("a server at home is", pn.dest_is_local(loc) is True)
    P = pn.PushNotifications
    c = P.__new__(P)
    c._links = lambda rid, changes=True: [("Web UI", WEB)]
    c._update_links = []
    for kind, end in (("slack", f"<{WEB}|Web UI>"), ("signal", WEB),
                      ("mattermost", f"[Web UI]({WEB})"),
                      ("homeassistant", "<b>"), ("apprise", WEB)):
        _, body, _ = c._prepare("complete", pn.Destination(kind, None, False),
                                "T", "a <b>", None)
        check(f"{kind}: its own kind of text", body.endswith(end)
              and (WEB in body) == (kind != "homeassistant"), body)
    _, body, _ = c._prepare("complete", pn.Destination(
        "slack", None, False), "T", "x" * 9000, None)
    check("a text too long for it is cut, the links kept",
          len(body) < 3600 and body.endswith("|Web UI>"), len(body))
    check("pictures: not to Bark", not P._takes_picture("bark", [])
          and P._takes_picture("slack", []))


def t_settings():
    print("Settings")
    s = st.validate(dict(enabled=True, destinations=[
        dest("mattermost", service_mention="@here")]), st.defaults("U1"), ENV)
    check("a mention typed with its @: kept without",
          s["destinations"][0]["service_mention"] == "here")
    for kind in services.TYPES + (services.OTHER,):
        d = dest(kind)
        if kind == services.OTHER:
            d["secret"] = "ntfys://ntfy.example.com/topic?priority=high"
        field = st.CHANNEL_FIELD.get(kind)
        page = {k: d[k] for k in ("id", "type", "name", *st.DEST_PUSH_FIELDS,
                                  "secret")}
        s = st.validate(dict(enabled=True, destinations=[page], dest_channels={
            "d1": d["service_channel"]}), st.defaults("U1"), ENV)
        got = s["destinations"][0]
        check(f"{kind}: a filled in one passes, and is sent to",
              not got.get("problem") and len(st.push_views(s)) == 1,
              got.get("problem"))
        if kind != "signal":
            text = "\n".join(st.destination_lines(s["destinations"]))
            back = json.dumps(st.backup(s, "1", "now"))
            shown = json.dumps(st.shown(s))
            check(f"{kind}: its secret only in the secrets file",
                  d["secret"] not in text + back + shown
                  and st.dest_secrets(got)["d1.secret"] == d["secret"])
        if field:
            for bad in ("no way", "https://example.com/x y"):
                w = st.validate(dict(enabled=True, destinations=[page],
                                     dest_channels={"d1": bad}),
                                st.defaults("U1"), ENV)["destinations"][0]
                check(f"{kind}: channel {bad!r} refused at its field",
                      w.get("problem_field") == "service_channel",
                      w.get("problem"))
            w = st.validate(dict(enabled=True, destinations=[page],
                                 dest_channels={"d1": ""}),
                            st.defaults("U1"), ENV)["destinations"][0]
            check(f"{kind}: no channel for this printer: said",
                  w.get("problem_missing") and services.channel_labels()[kind]
                  in w["problem"], w.get("problem"))
        if kind in services.SERVERS:
            # A token goes nowhere but to the server it was typed for
            moved = dict(page, service_server="http://192.0.2.99", secret="")
            w = st.validate(dict(enabled=True, destinations=[moved]), s, ENV)
            check(f"{kind}: moved to another server: the token isn't sent "
                  "there", kind == "signal" or not
                  w["destinations"][0]["secret"]
                  and w["destinations"][0].get("problem"), w["destinations"])
    d = dest("slack", service_server="http://192.0.2.50")
    v = st.view(dict(st.defaults("U1"), enabled=True), d)
    check("Slack with a server left over from another type: Slack's own",
          "192.0.2.50" not in st.row_url(v, "complete", "high", ENV))
    was = st.validate(dict(enabled=True, destinations=[dest("slack")]),
                      st.defaults("U1"), ENV)
    now = dest("signal", secret="")
    got = st.validate(dict(enabled=True, destinations=[now]), was,
                      ENV)["destinations"][0]
    check("Slack changed to Signal, which has no token: Slack's is gone, "
          "and nothing is wrong", not got["secret"]
          and got.get("problem_field") in (None, "service_channel"), got)
    import configparser
    all_ = [dict(dest(k), id=f"d{i}", name=k)
            for i, k in enumerate(services.TYPES)]
    cfg = configparser.ConfigParser(interpolation=None)
    cfg.read_string("\n".join(st.destination_lines(all_)))
    back = st.parse_destinations(cfg)
    check("written to pushraker.conf and read back the same", all(
        a[k] == b[k] for a, b in zip(all_, back)
        for k in ("type", "name") + st.DEST_SERVICE_FIELDS)
        and len(back) == len(all_))
    lines = "\n".join(st.destination_lines([st.new_destination("ntfy", "n")]))
    check("an ntfy destination's section is as it was",
          "service_" not in lines, lines)
    meta = st.public_view(st.defaults("U1"), ENV, False, "1")["meta"]
    check("the page's list: the popular ones, then the rest, each by name; "
          "the one for everything else last",
          [t["type"] for t in meta["dest_types"]] == [
              "discord_dm", "discord", "email", "homeassistant", "ntfy",
              "telegram", "webhook", "bark", "gotify", "matrix",
              "mattermost", "pushbullet", "pushover", "rocketchat",
              "signal", "slack", "apprise"]
          and [t["popular"] for t in meta["dest_types"]]
          == [True] * 7 + [False] * 10
          and {t["type"] for t in meta["dest_types"]} == set(st.DEST_TYPES),
          meta["dest_types"])
    check("the page has a form for each",
          set(meta["services"]) == set(services.TYPES) | {"apprise"})


def t_private():
    print("Diagnostics")
    dests = [dict(dest(k), id=f"d{i}") for i, k in enumerate(services.TYPES)]
    s = {"destinations": dests, "dest_channels": {
        f"d{i}": d["service_channel"] for i, d in enumerate(dests)}}
    text = "\n".join(st.destination_lines(dests)) + "\n" + json.dumps(s) \
        + "\n" + "\n".join("sending " + made(d) for d in dests)
    out = scrub.scrub_text(text, scrub.settings_literals(s))
    left = [x for x in list(KEYS.values()) + [
        "+15550000001", "+15550000002", "ZmFrZWZha2U", "FAKEUSER0000FAKE0",
        "p:example.com", "C0123456789", "mobile_app_phone"] if x in out]
    check("no token, number, account or channel in them", not left, left)


def main():
    t_send()
    t_failures()
    t_other()
    t_component()
    t_settings()
    t_private()
    SRV.shutdown()
    print(f"\n{_passes} ok, {_failures} failed (Apprise "
          f"{apprise.__version__})")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(main())
