#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Slack, Matrix, Signal, Home Assistant, Bark and MQTT
(services.py, servicesend.py), against stand-ins on this computer that answer as each one's docs say.

  python3 tests/test_services.py
"""

import json
import logging
import os
import sys
import tempfile
import threading
import types
import urllib.parse
from email import message_from_bytes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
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
        "homeassistant": "FAKE.fakeFAKEfakeFAKEfake.FAKEfake",
        "bark": "FAKEfakeFAKEfakeFAKE00",
        "sms": "FAKE_sms-P@key00",
        "mqtt": "FAKEbrokerPassword00"}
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
        # Home Assistant
        if p.startswith("/api/services/") or "/media_source/" in p:
            if bearer != KEYS["homeassistant"]:
                return 401, b"401: Unauthorized"
            if "/media_source/" in p:
                return 200, {"media_content_id": "media-source://x"}
            if not p.endswith(("/mobile_app_phone",
                               "/persistent_notification")):
                return 400, b"400: Bad Request"
            return 200, []
        # Bark
        if p == "/push":
            if g["json"].get("device_key") != KEYS["bark"]:
                return 400, {"code": 400, "message": "failed to get device "
                             "token: not found", "timestamp": 1}
            return 200, {"code": 200, "message": "success", "timestamp": 1}
        # An SMS provider (one provider's field names; as a form, its key in a
        # header, at the other address)
        if p == "/sms/send/":
            if g["json"].get("api_key") != KEYS["sms"]:
                return 401, {"success": False, "reason": "bad key " + str(
                    g["json"].get("api_key"))}
            return 200, {"success": True, "to": g["json"]["to"]}
        if p.startswith("/sms-said/"):
            return 200, SMS_SAYS[p[10:]]
        if p == "/sms-page":
            return 200, b"<!DOCTYPE html><html><body>Sign in</body></html>"
        if p == "/sms-gone":
            return 504, b"no server"
        if p == "/sms-echo":
            return 401, ("no: " + KEYS["sms"] + " false 15550100004 hidden7 "
                         "5550100003").encode()
        if p == "/balance":
            return (405, b"no") if self.command == "POST" else (
                200, b"left: 17 for " + self.path.encode())
        if p == "/sms-form":
            return (201, b"OK 1") if self.headers.get("Authorization") \
                == "Bearer " + KEYS["sms"] else (403, b"no")
        return 404, b"<html>nothing</html>"


# What SMS providers answer with a 200: (sent or not, the words)
SMS_SAYS = {
    "no": {"success": False, "result": None, "reason": "no credit"},
    "no-text": {"Success": "false", "message": "blocked"},
    "no-ok": {"ok": False},
    "no-list": {"message-count": "1", "messages": [
        {"status": "4", "error-text": "Bad Credentials"}]},
    "yes": {"success": True, "reason": "", "error": None},
    "yes-list": {"messages": [{"status": "0", "message-id": "0A"}]},
    "yes-half": {"messages": [{"status": "0"}, {
        "status": "4", "error-text": "x"}]},
    "yes-plain": b"OK 1", "yes-other": {"error_code": None, "status": "queued"},
    "yes-odd": [1, 2], "yes-html": b"OK ID:12345<br>\n",
    "yes-xml": b"<?xml version='1.0'?><response><status>success</status>"
               b"</response>"}


SRV = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=SRV.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{SRV.server_address[1]}"
# The one without a server of one's own: at the stand-in
services.PUBLIC = dict(services.PUBLIC, slack=BASE)
PIC = os.path.join(tempfile.mkdtemp(), "U1_50pct_Benchy.jpg")
with open(PIC, "wb") as f:
    f.write(b"\xff\xd8\xff\xe0" + b"\0" * 500 + b"\xff\xd9")
DATA = open(PIC, "rb").read()
WEB = "http://192.0.2.7/"
SAID = []


class Said(logging.Handler):
    def emit(self, record):
        SAID.append(record.getMessage())


logging.getLogger("pushraker.send").addHandler(Said())
logging.getLogger("pushraker.send").setLevel(logging.INFO)
GOOD = {
    "slack": dict(service_channel="C0123456789"),
    "matrix": dict(service_server=BASE, service_channel="#p:example.com"),
    "signal": dict(service_server=BASE, service_user="+15550000001",
                   service_channel="+15550000002, group.ZmFrZWZha2U="),
    "homeassistant": dict(service_server=BASE,
                          service_channel="notify.mobile_app_phone"),
    "bark": dict(service_server=BASE),
    "mqtt": dict(service_server="mqtt://127.0.0.1:1883",
                 service_user="FAKEbrokerUser00",
                 service_channel="FAKEprinters/u1"),
    "sms": dict(service_server=BASE + "/sms/send/",
                service_user="5550100003", service_channel="+15550100004",
                service_key_name="api_key",
                service_sender_name="from",
                service_to_name="to",
                service_text_name="message", service_format="json",
                service_parts="2",
                service_extra="", service_balance="",
                service_check_certificate="")}
# (MQTT has a file of its own: tests/test_mqtt.py)
HTTP = tuple(t for t in services.TYPES if t != "mqtt")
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
    ap = pn.sending.Services()
    if not ap.add(url):
        return None, "address refused"
    text = services.escape_for(kind)(body or "a_b*c.gcode & <more>\nline 2")
    text = services.with_links(kind, text, [("Web UI", WEB)])
    ok = bool(ap.notify(title=title, body=text, attach=pic))
    return ok, pn.short_cause(list(SAID))


def t_send():
    print("Each service, as its docs say")
    for kind in HTTP:
        ok, why = go(kind)
        check(f"{kind}: text sent", ok is True, (why, GOT[-1:]))
        ok, why = go(kind, pic=PIC)
        check(f"{kind}: with a picture sent", ok is True, (why, GOT[-1:]))
        bad = {"signal": dict(service_user="+15550000009")}.get(
            kind, dict(secret=KEYS.get(kind, "")[:-1] + "9"))
        if kind == "sms":       # (its own words: t_sms)
            continue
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
          [g["json"]["recipients"] for g in GOT]
          == [["+15550000002"], ["group.ZmFrZWZha2U="]]
          and base64.b64decode(m["base64_attachments"][0]) == DATA
          and m["message"].endswith(f"line 2\n\nWeb UI: {WEB}"), m)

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
    ok, why = go("homeassistant", pic=PIC,
                 service_channel="persistent_notification")
    m = GOT[-1]["json"]
    check("...its own Notifications panel: the text and the links, nothing "
          "it can't show", ok and len(GOT) == 1 and "data" not in m
          and GOT[-1]["path"].endswith("/notify/persistent_notification")
          and m["message"].endswith(f"line 2\n\n[Web UI]({WEB})"),
          (why, GOT))
    check("...and it is said to have gone without the picture",
          services.no_picture(SAID), SAID)
    names = set()
    for _ in range(services_pictures() + 3):
        go("homeassistant", pic=PIC)
        names.add(GOT[0]["file"][1])
    check("...a few names used in turn: its folder doesn't fill",
          len(names) == services_pictures(), names)

    mine = names.pop().rpartition("_")[0]
    from pushraker import servicesend
    other = servicesend._ha_name(types.SimpleNamespace(group="U2"), ".jpg")
    check("...another printer's never in place of one of these",
          other.rpartition("_")[0] != mine, (mine, other))

    go("bark", prio="high", pic=PIC)
    m = GOT[-1]["json"]
    check("Bark: level, group, one address to open, no picture",
          m["level"] == "timeSensitive" and m["group"] == "U1"
          and m["url"] == WEB and len(GOT) == 1, m)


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
    for kind, where in (
            ("slack", "/api/chat"), ("matrix", "/_matrix/client"),
            ("signal", "/v2/send"), ("bark", "/push"),
            ("homeassistant", "/api/services")):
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
              ok is False and why == en["page"]
              and not services.is_final(why), why)
        ok, why = with_odd(("POST", where), (200, b"hello"), kind)
        # (Matrix hasn't been sent anything yet: the room isn't known)
        check("...an answer nobody knows: it was taken", (
            ok is False and why == en["odd"]) if kind == "matrix" else ok
            is True, (ok, why))
    for odd in ({}, b"ok", b""):
        ok, why = with_odd(("PUT", "/_matrix"), (200, odd), "matrix")
        check(f"matrix, {odd!r} for the message: taken, once", ok is True
              and len([g for g in GOT if g["method"] == "PUT"]) == 1,
              (ok, why, GOT))
    ok, why = go("matrix", service_server="http://127.0.0.1:9")
    check("nothing at the address: in words Pushraker already has",
          ok is False and pn.CAUSE_KEYS.get(why), why)
    logs = []
    for kind in HTTP:
        for kw in ({}, dict(service_server="http://127.0.0.1:9")):
            go(kind, pic=PIC, **kw)
            logs += [x for x in SAID]
        with_odd(("POST", "/"), (500, {"error": "x"}), kind)
        logs += SAID
    text = "\n".join(logs)
    check("no token and no address in what is logged", not any(
        k in text for k in KEYS.values()) and "127.0.0.1" not in text
        and "+1555" not in text, text[:600])


def t_component():
    print("Through the component")
    s = dict(st.defaults("U1"), enabled=True, printer_url="http://192.0.2.7")
    s["destinations"] = [dict(dest(k), id=f"d{i}", name=k) for i, k in
                         enumerate(services.TYPES)]
    opts = st.render_options(s, ENV)
    kinds = [x.split(",", 1) for x in opts["complete"].split("\n")]
    names = [services.kind_of(u.strip()) for _, u in kinds]
    check("each destination's address, its type known from it",
          names == list(services.TYPES), names)
    check("the links for the texts are handed on", "buttons" in opts)
    for kind in services.TYPES:
        check(f"{kind}: named in the console", kind in pn.CHANNEL_NAMES)
    loc = pn.Destination("slack", pn.sending.Services(), False)
    loc.ap.add(made(dest("slack")).replace(
        "://" + BASE[7:], "://slack.com"))
    check("Slack isn't on the home network (it waits for the internet)",
          pn.dest_is_local(loc) is False)
    loc = pn.Destination("signal", pn.sending.Services(), False)
    loc.ap.add(made(dest("signal")))
    check("a server at home is", pn.dest_is_local(loc) is True)
    P = pn.PushNotifications
    c = P.__new__(P)
    c._links = lambda rid, changes=True: [("Web UI", WEB)]
    c._update_links = []
    for kind, end in (("slack", f"<{WEB}|Web UI>"), ("signal", WEB),
                      ("homeassistant", "<b>")):
        _, body, _ = c._prepare("complete", pn.Destination(kind, None, False),
                                "T", "a <b>", None)
        check(f"{kind}: its own kind of text", body.endswith(end)
              and (WEB in body) == (kind != "homeassistant"), body)
    _, body, _ = c._prepare("complete", pn.Destination(
        "slack", None, False), "T", "x" * 9000, None)
    check("a text too long for it is cut, the links kept",
          len(body) < 3600 and body.endswith("|Web UI>"), len(body))
    check("pictures: not to Bark", not P._takes_picture("bark")
          and P._takes_picture("slack"))


def t_settings():
    print("Settings")
    s = st.validate(dict(enabled=True, destinations=[
        dest("slack", service_mention="@here")]), st.defaults("U1"), ENV)
    check("a mention typed with its @: kept without",
          s["destinations"][0]["service_mention"] == "here")
    for kind in services.TYPES:
        d = dest(kind)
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
            for bad in ("no way", "https://example.com/x y") \
                    if kind != "mqtt" else ("a/#", "$SYS/a"):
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
                  and (kind == "mqtt" or w["destinations"][0].get("problem")), w["destinations"])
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
    # Three types that only a test version had: such a destination isn't
    # loaded, and the settings and the other destinations are
    with tempfile.TemporaryDirectory() as d:
        store = st.Store(d, d, "U1")
        store.save(dict(store.load(), enabled=True, destinations=all_,
                        dest_channels={"d0": "C0123456789", "d1": "#r:x.org",
                                       "d2": "+15550000002"}))
        with open(store.settings_path) as f:
            text = f.read()
        with open(store.settings_path, "w") as f:
            f.write(text.replace("type: slack", "type: rocketchat").replace(
                "type: signal", "type: mattermost").replace(
                "type: bark", "type: pushbullet"))
        got = store.load()
        check("a destination of a type that was removed: the rest loads",
              got["enabled"] and [x["type"] for x in got["destinations"]]
              == ["matrix", "homeassistant", "mqtt", "sms"]
              and [v["provider"] for v in st.push_views(got)]
              == ["matrix", "homeassistant", "mqtt", "sms"]
              and got["dest_channels"]["d1"] == "#r:x.org", got)
        store.save(st.validate({"title_name": "X"}, got, ENV))
        check("...and is saved", [x["type"] for x in store.load()[
            "destinations"]] == ["matrix", "homeassistant", "mqtt", "sms"])
    lines = "\n".join(st.destination_lines([st.new_destination("ntfy", "n")]))
    check("an ntfy destination's section is as it was",
          "service_" not in lines, lines)
    meta = st.public_view(st.defaults("U1"), ENV, False, "1")["meta"]
    check("the page's list: the popular ones, then the rest, each by name",
          [t["type"] for t in meta["dest_types"]] == [
              "discord_dm", "discord", "email", "homeassistant", "ntfy",
              "telegram", "bark", "gotify", "matrix",
              "mqtt", "pushover", "signal", "slack", "sms", "webhook"]
          and [t["popular"] for t in meta["dest_types"]]
          == [True] * 6 + [False] * 9
          and {t["type"] for t in meta["dest_types"]} == set(st.DEST_TYPES),
          meta["dest_types"])
    check("the page has a form for each",
          set(meta["services"]) == set(services.TYPES))


def t_sms():
    print("SMS: any provider's own field names")
    ok, _ = go("sms", title="\u2705 U1 \U0001f5a8\ufe0f complete",
               body="\u043a\u0443\u0431\u0438\u043a.gcode\n\U0001f321\ufe0f 60 \u00b0C")
    g = GOT[-1]
    check("exactly the four fields, as JSON", ok is True and g["json"] == {
        "api_key": KEYS["sms"], "from": "5550100003",
        "to": "+15550100004",
        "message": "U1 complete\n\u043a\u0443\u0431\u0438\u043a.gcode"
                         "\n60 \u00b0C"}, g["json"])
    check("no button and no link in it", WEB not in str(g["json"])
          and services.with_links("sms", "x", [("Web UI", WEB)]) == "x")
    said = services.sms_answers(SAID)
    fit = servicesend._sms_fit
    ru = "\u0430"
    for parts, latin, other in ((1, 160, 70), (2, 306, 134), (3, 459, 201),
                                (5, 765, 335)):
        check(f"{parts} SMS: {latin} Latin characters, {other} in Russian",
              fit("a" * latin, parts) == "a" * latin
              and fit("a" * (latin + 1), parts) == "a" * (latin - 3) + "..."
              and fit(ru * other, parts) == ru * other
              and fit(ru * (other + 1), parts) == ru * (other - 3) + "...")
    check("one Russian letter: all of it counts as Russian",
          len(fit(ru + "a" * 200, 1)) == 70)
    check("one past where it is cut doesn't", len(fit("a" * 200 + ru, 1))
          == 160)
    check("a character of two isn't split between two SMSs",
          servicesend._sms_count("a" * 152 + "{" + "a" * 152) == 3
          and servicesend._sms_count(fit("a" * 152 + "{" + "a" * 200, 2)) == 2)
    check("{ takes the room of two", fit("{" * 81, 1) == "{" * 78 + "...")
    check("60 \u00b0C \u2026 doesn't cost an English text its room",
          fit("60 \u00b0C\u2026", 1) == "60 C...")
    check("what it answered is told, without the number",
          len(said) == 1 and said[0].startswith("200 {")
          and "true" in said[0] and "550000004" not in said[0], said)
    ok, why = go("sms", secret="wrong-key")
    said = services.sms_answers(SAID)
    check("refused: its status and its words, without the key", ok is False
          and why == "401 Unauthorized" and said[0].startswith("401 ")
          and "bad key ***" in said[0], (why, said))
    for says in SMS_SAYS:
        ok, why = go("sms", service_server=BASE + "/sms-said/" + says)
        check(f"a 200 that says {says}", ok is says.startswith("yes")
              and (ok or why == "refused by the SMS provider"), (ok, why))
    ok, why = go("sms", service_server=BASE + "/sms-said/no")
    said = services.sms_answers(SAID)
    said_no = said
    ok, why = go("sms", service_server=BASE + "/sms-page")
    check("a web page isn't an SMS that was sent", ok is False
          and "web page" in why, (ok, why))
    ok, why = go("sms", service_server=BASE + "/sms-gone")
    check("a gateway without its server: said", ok is False
          and why == "504 Gateway Timeout", (ok, why))
    go("sms", service_server=BASE + "/sms-echo", secret="Bearer "
       + KEYS["sms"], service_key_name="Authorization",
       service_extra="password=hidden7; test=false")
    said = services.sms_answers(SAID)
    check("nothing private in what is logged", len(said) == 1
          and said[0] == "401 no: *** false *** *** ***", said)
    said = said_no
    check("...its words are told", len(said) == 1 and said[0].startswith(
        "200 ") and "no credit" in said[0], said)
    ok, _ = go("sms", service_server=BASE + "/sms-form",
               service_key_name="Authorization",
               secret="Bearer " + KEYS["sms"], service_format="form",
               service_user="", service_sender_name="")
    check("as a form, the key in the Authorization header, no sender",
          ok is True and set(GOT[-1]["form"]) == {
              "to", "message"}, GOT[-1])
    ok, _ = go("sms", service_channel="+15550100004, +15550100005")
    people = pn.PushNotifications._people
    check("...and the time that takes is counted", people(types.SimpleNamespace(
        email=False, channel="sms", ap=[], url=made(dest(
            "sms", service_channel="+15550100004, +15550100005"),
            "default"))) == 2)
    check("two recipients: a message each", ok is True and [
        x["json"]["to"] for x in GOT] == [
            "+15550100004", "+15550100005"], GOT)
    check("numbers as people write them", st.tidy_field(
        "sms", "service_channel", "001-555-010 0004; +1 (555) 010.0005")
        == "+15550100004, +15550100005")
    for left, kept in (("https://api.example.com/left", True),
                       ("https://other.example.org/left", False)):
        was = st.defaults("U1")
        d = dict(st.new_destination("sms", "s"), secret="k" * 12, name="S",
                 service_server="https://api.example.com/send")
        d["secret_for"] = st.secret_stamp(st.view(dict(
            was, destinations=[d]), d))
        was["destinations"] = [d]
        got = st.validate({"destinations": [dict(
            {k: v for k, v in d.items() if not k.startswith("secret")},
            service_balance=left)]}, was, ENV)["destinations"][0]
        check(f"a balance address at {left[8:]}: the key is "
              + ("kept" if kept else "asked for again"),
              bool(got["secret"]) is kept, got["secret"])
    check("an address keeps the / at its end", GOT[-1]["path"]
          == "/sms/send/", GOT[-1]["path"])
    check("by default, only what email gets", st.dest_group("sms") == "email")

    go("sms", service_extra='type=text; test=true; n=5; id="007"; z=05')
    check("a provider's own fields go too", {
        k: v for k, v in GOT[-1]["json"].items()
        if k not in ("api_key", "from", "to", "message")} == {
            "type": "text", "test": True, "n": 5, "id": "007", "z": "05"},
        GOT[-1]["json"])
    check("a number without its country code is refused", not any(
        services.channel_ok("sms", x) for x in (
            "5550100004", "+05550100004", "15550100004", "+")))
    GOT.clear()
    said = servicesend.sms_balance(dest(
        "sms", service_balance=BASE + "/balance?a=1"))
    check("the balance: what the provider answers, without the key",
          said.startswith("200 left: 17") and KEYS["sms"] not in said
          and [g["method"] for g in GOT] == ["POST", "GET"]
          and "a=1" in said, (said, GOT))

    for typed, off in (("", False), ("true", False), ("false", True),
                       ("no", True)):
        d = dest("sms", service_check_certificate=typed)
        kept = st.validate({}, dict(st.defaults(), destinations=[d]), None)[
            "destinations"][0]["service_check_certificate"]
        check(f"the certificate, {typed or 'nothing'} in the file: "
              + ("not checked" if off else "checked"),
              ("verify=no" in made(d)) == off
              and kept == ("false" if off else ""), (made(d), kept))
    check("no other service can have it off", "verify=" not in made(
        dest("bark", service_check_certificate="false")))
    was, asked = servicesend.web.request, []

    def ask(*a, **kw):
        asked.append(kw.get("verify", True))
        return was(*a, **dict(kw, verify=True))
    servicesend.web.request = ask
    try:
        for no in ("false", ""):
            go("sms", service_check_certificate=no)
            servicesend.sms_balance(dest(
                "sms", service_balance=BASE + "/balance",
                service_check_certificate=no))
        go("bark")
    finally:
        servicesend.web.request = was
    check("ticked: neither a message nor the balance checks it, and what is "
          "sent next does", asked == [False] * 3 + [True] * 4, asked)

    def wrong(**more):
        d = dest("sms", **more)
        got = st.validate({}, dict(st.defaults(), destinations=[d]),
                          None)["destinations"][0]
        return [p["field"] for p in got.get("problems") or []
                if p["field"] not in ("service_channel", "system_channels")]
    check("nothing wrong", wrong() == [], wrong())
    for name, more, field in (
            ("a field name used twice", dict(service_to_name="api_key"),
             "service_to_name"),
            ("a field name with a space", dict(service_text_name="my text"),
             "service_text_name"),
            ("a sender without its field name", dict(service_sender_name=""),
             "service_sender_name"),
            ("extra fields that can't be read", dict(service_extra="a b"),
             "service_extra"),
            ("an extra field with a name used already", dict(
                service_extra="api_key=1"), "service_extra"),
            ("a balance address that isn't one", dict(service_balance="x y"),
             "service_balance"),
            ("a key in the address", dict(service_server=BASE + "/s?k=1"),
             "service_server")):
        check(name, wrong(**more) == [field], wrong(**more))
    # Kept in the settings file, and read again
    with tempfile.TemporaryDirectory() as tmp:
        store = st.Store(tmp, tmp, "U1")
        d = dest("sms")
        store.save(st.validate({}, dict(st.defaults(), destinations=[d]),
                               ENV))
        got = store.load()["destinations"][0]
        check("saved and read again", all(got[k] == d[k] for k in (
            "service_server", "secret", "service_user",
            *services.SMS_FIELDS)), got)


def t_private():
    print("Diagnostics")
    dests = [dict(dest(k), id=f"d{i}") for i, k in enumerate(services.TYPES)]
    s = {"destinations": dests, "dest_channels": {
        f"d{i}": d["service_channel"] for i, d in enumerate(dests)}}
    text = "\n".join(st.destination_lines(dests)) + "\n" + json.dumps(s) \
        + "\n" + "\n".join("sending " + made(d) for d in dests)
    out = scrub.scrub_text(text, scrub.settings_literals(s))
    left = [x for x in list(KEYS.values()) + [
        "+15550000001", "+15550000002", "550000004", "ZmFrZWZha2U", "FAKEUSER0000FAKE0",
        "p:example.com", "C0123456789", "mobile_app_phone",
        "FAKEbrokerUser00", "FAKEprinters"] if x in out]
    check("no token, number, account or channel in them", not left, left)


def t_problems():
    """All that is wrong with a destination, not only the first."""
    print("Every problem of a destination")
    cases = {
        "mqtt": ({}, ["service_server"]),
        "sms": ({}, ["service_server", "secret", "service_key_name",
                     "service_to_name", "service_text_name"]),
        "matrix": ({}, ["service_server", "secret"]),
        "signal": ({}, ["service_server", "service_user"]),
        "gotify": ({}, ["gotify_server", "secret"]),
        "pushover": ({"pushover_device": "a b"},
                     ["pushover_user", "secret", "pushover_device"]),
        "ntfy": ({"auth": "basic"}, ["server", "username", "secret"]),
        "email": ({"email_port": 0, "email_username": "me"},
                  ["email_port", "email_host", "email_password",
                   "email_from"])}
    for kind, (more, want) in cases.items():
        d = dict(st.new_destination(kind, "d1"), **more)
        got = st.validate({}, dict(st.defaults(), destinations=[d]),
                          None)["destinations"][0]
        # (its notifications go there as they are: the printer's topic or
        # recipients and the System notifications' are missing as well)
        chan = st.CHANNEL_FIELD.get(kind)
        want += [chan, "system_channels"] \
            if kind in st.CHANNEL_REQUIRED else []
        fields = [p["field"] for p in got.get("problems") or []]
        check(f"{kind}: all of them", fields == want, got.get("problems"))
        check("...the first as before", got["problem_field"] == want[0]
              and got["problem"] == got["problems"][0]["message"], got)


def main():
    t_send()
    t_failures()
    t_component()
    t_settings()
    t_problems()
    t_sms()
    t_private()
    SRV.shutdown()
    print(f"\n{_passes} ok, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(main())
