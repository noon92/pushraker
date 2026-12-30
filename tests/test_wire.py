#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What each kind of destination is sent, request for request (wire.py), and
what Pushraker makes of its answers. Kept in tests/fixtures/wire-*.json as
they were when Apprise sent them.

  python3 tests/test_wire.py [part of a case's name ...]
  python3 tests/test_wire.py --show [part of a case's name ...]
  python3 tests/test_wire.py --record FILE      write what is sent now
"""

import asyncio
import http
import json
import logging
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
          "all_proxy", "ALL_PROXY"):
    os.environ.pop(k, None)
os.environ["TZ"] = "UTC"
time.tzset()
import test_pushraker as tp  # noqa: E402
import wire  # noqa: E402

pn = tp.pn
st = pn.cfgmod

TITLE, TEXT = "U1 complete", "Benchy\n\nTook 1 h 12 min\nLayer 240 / 240"
CYRILLIC = "🏁 печать успешна", "яхта 🚤\n\nушло три по12 штук"
MARKUP = "A <b>bold</b> & \"title\"", \
    "<i>x</i> & 'y' *z* _u_ [a](b) # c `d` \\ e | 50%25 + 1 ~ {f}\n#2\n- g"
SPACED = "  Ends  ", "\n first line \n\n\nthird, with a tab\there \n\n"
LONG = "Long", "A line of some length, number one.\n" * 200
LONG_CYRILLIC = "эпос", "тест длины выше любого, счёт раз.\n" * 200
LONG_TITLE = "Title " * 60, TEXT
# (each is five characters in HTML, and one of what is seen)
ESCAPED = "Signs", "&" * 3400
CARD = {"state": "printing", "extruder": (210.4, 210.0), "bed": (60.0, 0.0),
        "progress": 0.42, "print_time": "1 h 2 min", "eta": 1767225600,
        "eta_text": "00:00", "layer": 12, "layers": 240, "file": "Benchy",
        "name": "U1"}
TOO_LARGE = http.HTTPStatus(413).phrase
KEY = "AbCdEfGhIjKlMnOpQrStUvWxYz0123"
WEBHOOK = "https://discord.com/api/webhooks/123456789012345678/" + KEY * 2
MAIL = dict(email_host="smtp.example.com", email_port=587,
            email_security="starttls", email_username="me@example.com",
            email_password="p w:/@", email_from="me@example.com",
            email_to="you@example.org")

# {name: (channel, settings)}
DESTS = {
    "telegram": ("telegram", dict(
        provider="telegram", secret="123456789:" + KEY + "abcd1",
        telegram_chat="12345678")),
    "telegram group": ("telegram", dict(
        provider="telegram", secret="123456789:" + KEY + "abcd1",
        telegram_chat="-1001234567890")),
    "telegram channel": ("telegram", dict(
        provider="telegram", secret="123456789:" + KEY + "abcd1",
        telegram_chat="@my_channel")),
    "pushover": ("pushover", dict(
        provider="pushover", pushover_user="u" + KEY[:29],
        secret="a" + KEY[:29], pushover_device="")),
    "pushover device": ("pushover", dict(
        provider="pushover", pushover_user="u" + KEY[:29],
        secret="a" + KEY[:29], pushover_device="my_phone")),
    "gotify": ("gotify", dict(
        provider="gotify", gotify_server="https://gotify.example.com",
        secret="A" + KEY[:14])),
    "gotify path": ("gotify", dict(
        provider="gotify", gotify_server="http://192.168.1.30:8080/push",
        secret="A" + KEY[:14])),
    "ntfy": ("ntfy", dict(
        provider="ntfy", server="https://ntfy.sh", topic="u1_x9",
        auth="none", secret="", username="")),
    "ntfy token": ("ntfy", dict(
        provider="ntfy", server="https://ntfy.sh", topic="u1_x9",
        auth="token", secret="tk_" + KEY[:29], username="")),
    "ntfy login": ("ntfy", dict(
        provider="ntfy", server="http://192.168.1.30:8080", topic="u1_x9",
        auth="basic", username="me", secret="p w:/@")),
    "ntfy other letters": ("ntfy", dict(
        provider="ntfy", server="http://192.168.1.30:8080", topic="u1_x9",
        auth="basic", username="me", secret="Grün ✓ ")),
    "discord": ("discord", dict(
        provider="discord", secret=WEBHOOK, discord_mention="everyone")),
    "discord thread": ("discord", dict(
        provider="discord", secret=WEBHOOK + "?thread_id=4567890",
        discord_mention="role:123456789012345678")),
    "discord dm": ("discord", dict(
        provider="discord_dm", secret="MTIz.abcdef." + KEY,
        discord_user="123456789012345678")),
    "webhook": ("webhook", dict(webhook_url="https://example.com/hook")),
    "webhook query": ("webhook", dict(
        webhook_url="http://me:pw@192.168.1.30:8123/api/x?key=a%20b&t=1")),
    "webhook odd": ("webhook", dict(
        webhook_url="https://example.com//a+b?a=1&a=2")),
    "email": ("email", MAIL),
    "email people": ("email", dict(
        MAIL, email_to="you@example.org, o.ther+x@example.com, "
        "third@sub.example.net")),
    "email ssl": ("email", dict(MAIL, email_security="ssl", email_port=465)),
    "email open": ("email", dict(
        MAIL, email_host="192.168.1.30", email_security="none",
        email_port=25, email_username="", email_password="")),
    "email user": ("email", dict(MAIL, email_username="someone",
                                 email_password="a b")),
}
for _t, _more in {
        "slack": dict(service_channel="C0123456789", secret="xoxb-" + KEY),
        "matrix": dict(service_server="https://matrix.example.com",
                       service_channel="#p:example.com",
                       secret="syt_" + KEY),
        "signal": dict(service_server="http://192.168.1.10:8080",
                       service_user="+15550000001", service_channel=
                       "+15550000002, +15550000003"),
        "homeassistant": dict(
            service_server="http://homeassistant.local:8123",
            service_channel="notify.mobile_app_phone",
            secret="FAKE.fake." + KEY),
        "bark": dict(service_server="", secret=KEY[:22])}.items():
    DESTS[_t] = (_t, dict(_more, provider=_t))
# (MQTT isn't HTTP: tests/test_mqtt.py)
# One of each kind, for what every kind is tried with
KINDS = ("telegram", "pushover", "gotify", "ntfy", "ntfy token", "discord",
         "discord dm", "webhook", "email", "slack", "matrix", "signal",
         "homeassistant", "bark")


def cases():
    """{name: (destination, what)}"""
    out = {}

    def add(dest, what, **kw):
        out[f"{dest}: {what}"] = (dest, kw)
    for d in DESTS:
        add(d, "text")
        add(d, "picture", picture=True)
    for d in KINDS:
        for p in ("min", "low", "high", "max"):
            add(d, p, prio=p)
        add(d, "cyrillic", say=CYRILLIC)
        add(d, "cyrillic, picture", say=CYRILLIC, picture=True)
        add(d, "markup", say=MARKUP)
        add(d, "markup, picture", say=MARKUP, picture=True)
        add(d, "spaces", say=SPACED)
        add(d, "no text", say=("Only a title", ""))
        add(d, "long", say=LONG)
        add(d, "long, picture", say=LONG, picture=True)
        add(d, "long cyrillic, picture", say=LONG_CYRILLIC, picture=True)
        add(d, "long title", say=LONG_TITLE)
        add(d, "full of &", say=ESCAPED)
        add(d, "low, picture", prio="low", picture=True)
        add(d, "links", links=True, picture=True)
        add(d, "links on an error", links=True, rid="error")
        add(d, "png", picture="50% of a бен'ч.png")
        add(d, "picture refused", picture=True, refuse="picture")
        for code in (400, 401, 403, 404, 413, 429, 500, 503):
            add(d, f"answers {code}", refuse=code)
        add(d, "asked to wait", refuse=429, wait="7")
        add(d, "connection refused", refuse="down")
        add(d, "a file", send_file=True)
    for d in ("discord", "discord dm", "email"):
        add(d, "card", card=CARD)
        add(d, "card, picture", card=CARD, picture=True)
    add("telegram group", "topic", topic="15")
    add("telegram group", "topic, picture", topic="15", picture=True)
    add("telegram group", "topic, long, picture", topic="15", say=LONG,
        picture=True)
    add("ntfy token", "topic", topic="other_topic")
    for word, no in (("login", "535 5.7.8 Bad credentials"),
                     ("from", "553 5.7.1 Not you"),
                     ("to", "550 5.1.1 No such user"),
                     ("to", "450 4.2.0 Later"),
                     ("data", "554 5.7.1 Spam"),
                     ("data", "451 4.7.1 Busy")):
        add("email", f"{word} {no[:3]}", letter=(word, no))
    add("email people", "one refused", letter=(
        "third@sub.example.net", "550 5.1.1 No such user"))
    return out


def good(asked):
    """What each service answers when all is well."""
    to = asked["to"]
    if "api.telegram.org" in to:
        return 200, {"ok": True, "result": {"message_id": 1}}
    if "discord.com" in to:
        return 200, {"id": "42"}
    if "pushover" in to:
        return 200, {"status": 1, "request": "x"}
    if "slack.com" in to:
        return 200, {"ok": True, "file_id": "F1", "ts": "1.2",
                     "upload_url": "https://files.slack.com/upload/1"}
    if "/_matrix/" in to:
        return 200, {"room_id": "!r:example.com", "event_id": "$1",
                     "content_uri": "mxc://example.com/a"}
    if "/api/services/" in to:
        return 200, []
    if to.endswith("/push"):
        return 200, {"code": 200, "message": "success"}
    return 200, {"id": 1}


def has_picture(asked):
    said = json.dumps(asked["body"])
    return "bytes, " in said


def make(url):
    ap = pn.sending.Services()
    assert ap.add(url), url
    return ap


def settings(name, links):
    channel, more = DESTS[name]
    s = dict(st.defaults("U1"), enabled=True, name="U1")
    s["printer_url"] = "http://192.168.1.20/" if links else ""
    if channel in pn.services.TYPES:
        s = dict(s, destinations=[])
        d = dict(st.new_destination(channel, "s"),
                 **{k: v for k, v in more.items() if k != "provider"})
        return dict(st.view(dict(s, destinations=[d]), d),
                    **{k: s[k] for k in ("printer_url",)})
    s = dict(s, secret="", **{k: "" for k in (
        "discord_mention", "pushover_device") if k not in more})
    s.update(more)
    return s


async def one(net, name, dest, prio="default", say=(TITLE, TEXT),
              picture=False, links=False, rid="complete", refuse=None,
              wait="", card=None, topic="", send_file=False, letter=None):
    """What goes out for one case, and what Pushraker says of it."""
    channel, _more = DESTS[dest]
    s = settings(dest, links)
    env = st.Env()
    if channel == "webhook":
        url = st.webhook_url(s, rid, env)
    elif channel == "email":
        url = st.email_url(s, inline=not send_file)
    else:
        url = st.row_url(s, rid, prio, env)
    if topic:
        url = st.with_topic(url, topic)
    _server, c = tp.make({}, {})
    # (no settings of its own: the links below are what it has)
    c.settings = None
    c.buttons = None
    c.web_ui_url = "http://192.168.1.20/" if links else ""
    c.camera_url = "http://192.168.1.20/webcam/?a=1&b=2" if links else ""
    c.error_index_url = "https://example.com/errors/" if links else ""
    c._thread = {"id": "1767225600.77.123", "file": "Benchy.gcode"}
    c._pushraker_error = lambda *a, **k: None
    work = os.path.join(tp.WORK, "wire")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    path = None
    if picture:
        path = os.path.join(work, picture if isinstance(picture, str)
                            else "U1_100pct_Benchy.jpg")
        with open(path, "wb") as f:
            f.write((b"\x89PNG\r\n\x1a\n" if path.endswith("png")
                     else b"\xff\xd8\xff\xe0") + b"\0" * 500 + b"\xff\xd9")
    if send_file:
        path = os.path.join(work, "pushraker-U1-backup.json")
        with open(path, "w") as f:
            f.write('{"name": "U1"}')
    d = pn.Destination(channel, make(url), channel == "email", dest, url)
    title, body = say
    t, text, headers = c._prepare(
        rid, d, title, body, path if not send_file else None, card)

    def answer(asked):
        if refuse == "picture" and has_picture(asked):
            return 413, {"ok": False, "error": "too large"}
        if isinstance(refuse, int):
            return (refuse, {}) + (({"Retry-After": wait},) if wait else ())
        return good(asked)

    def mail(kind, value):
        if refuse == "picture" and kind == "data" and b"image/" in value:
            return "552 5.3.4 Too big"
        if isinstance(refuse, int) and kind == "data":
            return "554 5.0.0 No"
        return letter[1] if letter and letter[0] in (kind, value) else None
    net.out, net.answer, net.mail = [], answer, mail
    net.down = refuse == "down"
    pn.servicesend._rooms.clear()
    pn.discord._dm_channels.clear()
    ticket = c._reserve(channel, rid)
    result = {}
    ok = await c._attempts(rid, d, ticket, t, text, headers, path, result,
                           card if channel == "discord" else None)
    await ticket.gate.done(ticket.ticket)
    said = {"ok": ok, "attempts": result.get("attempts"),
            "log": [x[1] for x in result.get("log") or []]}
    for k in ("cause", "picture", "missed"):
        if result.get(k):
            said[k] = result[k]
    return {"sent": json.loads(json.dumps(net.out)), "said": said}


def in_order(case):
    """The fields of a form are the same in any order."""
    for asked in case["sent"]:
        parts = (asked.get("body") or {}).get("parts") \
            if "method" in asked else None
        if parts:
            asked["body"] = {"parts": sorted(parts, key=str)}
        if "query" in asked:
            asked["query"].sort()
    return case


def expected(channel, name, was, version):
    """What was sent, with what is different now."""
    was = json.loads(json.dumps(was))
    if name == "discord: answers 401":
        # (said in words now, as 404 is)
        said = json.dumps(was["said"]).replace(
            "401 Unauthorized", pn.services.cause("webhook"))
        was["said"] = json.loads(said)
    if channel in pn.services.TYPES or channel == "discord":
        return same_words(was)   # (Pushraker's own already)
    for asked in was["sent"]:
        # It says who it is
        if channel == "email":
            asked["email"]["headers"]["X-Application"] = "Pushraker"
        elif asked["headers"]["user-agent"] == "Apprise" \
                and channel != "ntfy":
            asked["headers"]["user-agent"] = "pushraker"
        # A picture on a low priority arrives without a sound too
        if channel == "telegram" and ("low" in name or ": min" in name) \
                and "parts" in asked["body"]:
            asked["body"]["parts"].append(
                ["disable_notification", None, None, "True"])
    if channel == "ntfy" and version == "2.4.0":
        for asked in was["sent"]:
            if asked["headers"]["user-agent"] != "pushraker":
                ntfy(asked)
    if name == "email: png":
        png(was["sent"][0]["email"]["body"])
    return same_words(was)


def same_words(was):
    """Python 3.13 has another name for 413 than before; and why a connection
    failed is said for every service, on every printer."""
    def new(x):
        if isinstance(x, str):
            x = x.replace("Request Entity Too Large", TOO_LARGE).replace(
                "Content Too Large", TOO_LARGE)
        return x
    said = was["said"]
    said["log"] = [new(x) for x in said["log"]]
    if "cause" in said:
        said["cause"] = new(said["cause"])
    if was["said"].get("cause") == "could not connect":
        said["cause"] = "connection refused"
        said["log"] = [x.replace("could not connect", "connection refused")
                       for x in said["log"]]
    return was


def ntfy(asked):
    """As Pushraker always sent it where Apprise was old (the Creality Hi):
    to the topic's own address, all but the text or the picture after the ?.
    ntfy documents both ways."""
    heads, body = asked["headers"], asked["body"]
    heads["user-agent"] = "pushraker"
    heads.pop("content-type", None)
    asked["query"] += [["priority", heads.pop("x-priority", "default")]]
    if heads.get("x-actions"):
        asked["query"] += [["actions", heads.pop("x-actions")]]
    if "json" in body and "topic" in body["json"]:
        j = body["json"]
        asked["to"] += j["topic"]
        asked["query"] += [["title", j["title"]]]
        asked["body"] = {"text": j["message"]}
    else:
        asked["method"] = "PUT"


def png(body):
    """A name with letters or signs an ID can't have: the picture was in the
    email twice. (Pushraker gives every picture a name without them:
    component._image_name; this is for one it couldn't copy)"""
    page, picture = body[1][0][1][1], body[1][1]
    page[1] = page[1].partition("<br/><img ")[0].replace(
        "cid:50% of a бен&#x27;ч.png", "cid:picture.png")
    picture[0]["id"] = "<picture.png>"


async def everything(only=()):
    out = {}
    pn.SEND_RETRY_DELAYS = (0, 0, 0, 0)
    # (no attempts after the first minute's)
    pn.SEND_LATER_FOR = pn.INTERNET_WAIT = 60.
    pn.SEND_LATER_EVERY = 1000.
    pn.SEND_GAP = {}
    pn.has_internet = lambda *a: True
    waits, wait_of = [], pn.answers.wait_of
    pn.answers.wait_of = lambda x: waits.append(wait_of(x)) or 0.
    ids = iter(range(10 ** 9))
    pn.arrivedmod.uuid.uuid4 = lambda: type("U", (), {
        "hex": f"id{next(ids)}"})()
    pn.servicesend._ha_name = lambda job, ext: "pushraker_x" + ext
    with wire.Net() as net:
        for name, (dest, kw) in cases().items():
            if only and not any(x in name for x in only):
                continue
            ids = iter(range(10 ** 9))
            waits.clear()
            t0 = time.monotonic()
            out[name] = await one(net, name, dest, **kw)
            if any(waits):
                out[name]["said"]["asked"] = max(waits)
            if os.environ.get("SLOW") and time.monotonic() - t0 > .5:
                print(f"{time.monotonic() - t0:.1f} s: {name}", flush=True)
    return out


def main():
    logging.getLogger().addHandler(logging.NullHandler())
    logging.getLogger().setLevel(100)
    args = sys.argv[1:]
    if args[:1] == ["--record"]:
        got = asyncio.run(everything())
        with open(args[1], "w", encoding="utf-8") as f:
            f.write("{\n" + ",\n".join(
                f"{json.dumps(k)}: " + json.dumps(
                    v, ensure_ascii=False, sort_keys=True)
                for k, v in got.items()) + "\n}\n")
        print(f"{len(got)} cases: {args[1]}")
        return 0
    if args[:1] == ["--show"]:
        print(json.dumps(asyncio.run(everything(args[1:])), indent=1,
                         ensure_ascii=False))
        return 0
    got = asyncio.run(everything(args))
    bad = 0
    for version, skipped in (("2.4.0", ()), ("1.2.0", ("telegram", "email"))):
        # (1.2.0 sent Telegram's picture as a second message, couldn't send
        # to a channel or a topic there, and attached an email's picture
        # below it: these two are as 2.4.0 did it)
        with open(os.path.join(HERE, "fixtures",
                               f"wire-apprise-{version}.json"),
                  encoding="utf-8") as f:
            was = json.load(f)
        for name, now in got.items():
            channel = DESTS[name.partition(":")[0]][0]
            if channel in skipped:
                continue
            want = expected(channel, name, was[name], version)
            if in_order(json.loads(json.dumps(now))) != in_order(want):
                bad += 1
                print(f"  FAIL  {name}: not as Apprise {version} sent it, but "
                      "for the known differences\n    wanted "
                      + json.dumps(want, ensure_ascii=False)[:1500]
                      + "\n    got    "
                      + json.dumps(now, ensure_ascii=False)[:1500])
    print(f"{2 * len(got) - bad} passed, {bad} failed")
    return 1 if bad else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
