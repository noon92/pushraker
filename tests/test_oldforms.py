#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Addresses written by hand in moonraker.conf, in the forms the versions up
to 0.5.0b3 took: each still sends, and where to (oldforms.py).

  python3 tests/test_oldforms.py
"""

import asyncio
import logging
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
          "all_proxy", "ALL_PROXY"):
    os.environ.pop(k, None)
import test_pushraker as tp  # noqa: E402
import wire  # noqa: E402

pn = tp.pn
BOT = "123456789:AbCdEfGhIjKlMnOpQrStUvWxYz0123abcd1"
USER, APP = "u" * 30, "a" * 30
HOOK = "123456789012345678/" + "AbCdEfGhIj" * 6
_passes = _failures = 0

# (what is written, [what is in each request or email that goes out])
FORMS = (
    ("ntfys://ntfy.example.com/u1?priority=5&tags=a", [
        ("https://ntfy.example.com/u1", "'priority', 'max'", "'tags', 'a'")]),
    ("ntfy://me:p%20w@10.0.0.2:8080/a/b", [
        ("http://10.0.0.2:8080/a", "Basic bWU6cCB3"),
        ("http://10.0.0.2:8080/b", "Basic bWU6cCB3")]),
    ("ntfys://tk_abc@ntfy.example.com/u1", [("Bearer tk_abc",)]),
    ("ntfy://u1topic", [("https://ntfy.sh/u1topic",)]),
    ("https://ntfy.sh/u1", [("https://ntfy.sh/u1",)]),
    (f"tgram://bot{BOT}/12345/-10099?topic=7&silent=yes", [
        (f"/bot{BOT}/sendMessage", "'chat_id': 12345",
         "'message_thread_id': 7", "'disable_notification': True"),
        ("'chat_id': -10099",)]),
    (f"tgram://{BOT}/?to=12345", [("'chat_id': 12345",)]),
    (f"pover://{USER}@{APP}/phone/tablet?priority=emergency&interval=60", [
        ("'device', 'phone,tablet'", "'priority', '2'", "'retry', '60'",
         "'expire', '3600'")]),
    (f"pover://{USER}@{APP}/#ggg", [("'user', 'ggg'",)]),
    ("gotifys://g.example.com/sub/tokentokentok?priority=9", [
        ("https://g.example.com/sub/message", "'x-gotify-key': "
         "'tokentokentok'", "'priority': 8")]),
    ("mailtos://me:pw@gmail.com", [
        ("smtp.gmail.com:587", "'starttls'", "['me@gmail.com', 'pw']",
         "'to': ['me@gmail.com']", "Pushraker <me@gmail.com>")]),
    ("mailtos://me:pw@yahoo.com", [("smtp.mail.yahoo.com:465", "'ssl'")]),
    ("mailtos://me:pw@example.com?smtp=mail.example.com&mode=ssl"
     "&to=a@x.example&cc=b@x.example&reply=c@x.example&from=U1", [
         ("mail.example.com:465", "'ssl'", "'to': ['a@x.example']",
          "U1 <me@example.com>", "'Reply-To': 'c@x.example'"),
         ("'to': ['b@x.example']",)]),
    ("mailto://example.com?user=me&pass=pw&mode=starttls&to=a@x.example", [
        ("example.com:587", "'starttls'", "['me', 'pw']")]),
    ("jsons://u:p@h.example.com/x?method=put&+X-Key=k&-q=1&:event=done"
     "&:message=text&:title=", [
         ("'PUT'", "https://h.example.com/x", "('q', '1')", "'x-key': 'k'",
          "'text': ", "'event': 'done'")]),
    ("discord://" + HOOK, [("/webhooks/" + HOOK,)]),
    ("https://discord.com/api/webhooks/" + HOOK, [("/webhooks/" + HOOK,)]),
    ("slack://xoxb-1234-1234-abcdef/#general", [
        ("chat.postMessage", "Bearer xoxb-1234-1234-abcdef",
         "'channel': '#general'")]),
    ("matrixs://syt_x@m.example.com/#room:example.com", [
        ("/join/%23room%3Aexample.com", "Bearer syt_x"), ("/send/",)]),
    ("signal://10.0.0.2:8080/+15550000001/+15550000002", [
        ("http://10.0.0.2:8080/v2/send", "+15550000001", "+15550000002")]),
    ("hassio://10.0.0.2/a.token", [
        ("http://10.0.0.2:8123/api/services/notify/persistent_notification",
         "Bearer a.token")]),
    ("barks://b.example.com/devicekey", [
        ("https://b.example.com/push", "'device_key': 'devicekey'")]),
    # A + is one (nothing after the ? has it for a space); each gets one
    ("mailtos://me:pw@example.com?to=me+print@example.com", [
        ("'to': ['me+print@example.com']",)]),
    ("mailtos://me:pw@example.com?to=a@x.example%20b@x.example,A@x.example"
     "&cc=a@x.example&bcc=c@x.example", [
         ("'login'",), ("'to': ['b@x.example']",),
         ("'to': ['c@x.example']",)]),
    ("jsons://h.example.com/x?:a=b+c&+X-Key=k+l", [
        ("'a': 'b+c'", "'x-key': 'k+l'")]),
    # A channel with or without its @; a number stays one
    (f"tgram://{BOT}/mychannel/@other/@12345/mychan:7/my.chan", [
        ("'chat_id': '@mychannel'",), ("'chat_id': '@other'",),
        ("'chat_id': 12345",), ("'chat_id': '@mychan'",
                                "'message_thread_id': 7")]),
    # No chat: the bot's owner, looked up once (then sent to again)
    (f"tgram://{BOT}/", [("/getUpdates",), ("'chat_id': 777",)]),
    (f"tgram://{BOT}/?silent=yes", [("'chat_id': 777",)]),
    (f"tgram://{BOT}/my.chan", []),
    # A thread
    ("https://discord.com/api/webhooks/" + HOOK + "?thread_id=4567", [
        ("('thread_id', '4567')",)]),
    ("discord://U1@" + HOOK + "?thread=4567", [
        ("('thread_id', '4567')", "'username': 'U1'")]),
    # An address that can't be one: only that one isn't sent
    ("mailtos://me:pw@example.com?to=nobody", []),
    ("ntfys://192.168.1.300/x", []),
    ("nothing", []),
    # Several on one line: each to its own server
    (f"ntfys://ntfy.example.com/a, tgram://{BOT}/111  gotify://g.example.com"
     "/tokentokentok", [
         ("https://ntfy.example.com/a'",), ("'chat_id': 111",),
         ("http://g.example.com/message",)]),
    (f"ntfys://ntfy.example.com/a/tgram://{BOT}/111", []),
    # A server on this network, by its short name
    ("mailto://localhost?to=a@x.example", [
        ("localhost:25", "'to': ['a@x.example']", "root@localhost")]),
    ("mailto://me:pw@localhost?from=printer@localhost", [
        ("'from': 'printer@localhost'", "'to': ['printer@localhost']")]),
    ("mailto://me:pw@192.168.1.3", [("'to': ['me@192.168.1.3']",)]),
    # Without a topic or token: nowhere, least of all a public server
    ("ntfys://h.example.com/", []),
    ("ntfys://h.example.com", []),
    ("ntfy://me:pw@h.example.com/", []),
    ("gotify://g.example.com", []),
    ("gotify://g.example.com/", []),
    ("ntfy://h.example.com/?mode=cloud&to=u1", [("https://ntfy.sh/u1",)]),
    ("hassios://h.example.com/a.token", [
        ("https://h.example.com/api/services/",)]),
    ("mailtos://me:pw@example.com?reply=J%C3%B6rg%20<j@x.example>", [
        ("'Reply-To': 'Jörg <j@x.example>'",)]),
    # Several in one part, by commas
    ("ntfys://ntfy.example.com/a,b", [
        ("https://ntfy.example.com/a'",), ("https://ntfy.example.com/b'",)]),
    (f"tgram://{BOT}/12345,67890", [
        ("'chat_id': 12345",), ("'chat_id': 67890",)]),
    ("barks://b.example.com/key1,key2", [
        ("'device_key': 'key1'",), ("'device_key': 'key2'",)]),
    # A login, where a proxy in front asks for one; a token as the password
    ("ntfys://:tk_abc@ntfy.example.com/a", [("Bearer tk_abc",)]),
    ("ntfys://:word@ntfy.example.com/a", [("Basic OndvcmQ=",)]),
    ("signals://me:p%40w@s.example.com/+15550000001/+15550000002", [
        ("https://s.example.com/v2/send", "Basic bWU6cEB3")]),
    ("barks://me:pw@b.example.com/key1", [
        ("https://b.example.com/push", "Basic bWU6cHc=")]),
    # A number without its +, or as it is printed
    ("signal://10.0.0.2:8080/15550000001/1-555-000-0002/group.abc=", [
        ("'number': '+15550000001'", "+15550000002"), ("group.abc=",)]),
    ("discord://" + HOOK + "?ping=@everyone", [("'content': '@everyone",)]),
    ("discord://" + HOOK + "?ping=%3C%40123%3E", [("<@123>",)]),
    ("discord://" + HOOK + "?ping=%3C%40%26123%3E", [("<@&123>",)]),
    # Nothing Pushraker sends to: the same
    ("ncloud://me:pw@cloud.example.com/me", []),
    ("slack://T1JJ3T3L2/A1BRTD4JD/TIiajkdnlazkcOXrIdevi7FQ/#general", []),
)


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {detail}")


def good(asked):
    if "getUpdates" in asked["to"]:
        return 200, {"ok": True, "result": [
            {"my_chat_member": {}}, {"message": {"from": {"id": 777}}},
            {"message": {"from": {"id": 888}}}]}
    if "/v2/send" in asked["to"]:
        return 201, {"timestamp": "1"}
    return 200, {"ok": True, "status": 1, "code": 200, "id": "1", "ts": "1.2",
                 "room_id": "!r:example.com", "event_id": "$1"}


async def limits(net):
    print("How long each waits: 10 s to connect, 60 s for an answer")
    from pushraker import web
    from unittest import mock
    from pushraker import oldforms
    real = web.request
    for form in ("ntfys://h.example.com/t", f"tgram://{BOT}/1",
                 f"pover://{USER}@{APP}", "gotifys://h.example.com/tokentok",
                 "jsons://h.example.com/x", "discord://" + HOOK,
                 "barks://h.example.com/key"):
        seen = []

        def request(self, *a, **kw):
            seen.append(kw.get("timeout"))
            return real(self, *a, **kw)
        ap = pn.sending.Services()
        ap.add(oldforms.ours(form)[0])
        with mock.patch.object(web, "request", request):
            await ap.async_notify(title="Done", body="Benchy")
        check(form[:20], seen and set(seen) == {
            (pn.SEND_CONNECT_TIMEOUT, pn.SEND_READ_TIMEOUT)}, seen)
    import smtplib
    from pushraker import mailsend
    seen, send = [], smtplib.SMTP.sendmail

    def sendmail(self, *a, **kw):
        seen.append((self.timeout, self.sock.gettimeout()))
        return send(self, *a, **kw)
    ap = pn.sending.Services()
    ap.add("mailto://h.example.com?from=a@x.example&to=b@x.example")
    with mock.patch.object(smtplib.SMTP, "sendmail", sendmail):
        await ap.async_notify(title="Done", body="Benchy")
    check("email: 15 s to connect, 60 s for an answer",
          seen == [(mailsend.CONNECT_TIMEOUT, mailsend.MAIL_TIMEOUT)]
          == [(15., 60.)], seen)


async def told_once(net):
    print("An address nothing can be sent to: told through the others, once")
    import tempfile
    folder = tempfile.mkdtemp(dir=tp.WORK)

    def start():
        tp.reset_world()
        c = pn.PushNotifications(tp.Config(tp.Server(), {
            "name": "U1", "started": "none, ntfy://10.0.0.9/x",
            "error": "none, ntfy://10.0.0.9/x?priority=max",
            "complete": "none, rocket://me:secretpw@r.example.com/x"}))
        c._upgraded_path = os.path.join(folder, "upgraded")
        pn._LEFT_OUT_TOLD.clear()
        return c
    net.out = []
    c = start()
    net.answer = lambda asked: (500, {})
    delays, pn.SEND_RETRY_DELAYS = pn.SEND_RETRY_DELAYS, (0, 0, 0, 0)
    later, pn.SEND_LATER_FOR = pn.SEND_LATER_FOR, 0.
    try:
        await c._left_out_tell()
        check("nobody has it: still owed", net.out
              and not c._left_out_marks(), net.out)
        net.out, net.answer = [], good
        c = start()
        await c._left_out_tell()
        said = str(net.out)
        check("told at the next start, once, without what is secret in it",
              len(net.out) == 1 and "10.0.0.9/x" in said
              and "complete" in said and "rocket://" in said
              and "secretpw" not in said, net.out)
        net.out = []
        c = start()
        await c._left_out_tell()
        check("...and not at the one after", not net.out, net.out)
        check("...and nothing else changed", pn.ERROR_ROW not in c.rows,
              list(c.rows))
    finally:
        pn.SEND_RETRY_DELAYS, pn.SEND_LATER_FOR = delays, later


async def no_owner(net):
    print("Telegram without a chat, and nobody has written to the bot")
    pn.pushsend._owners.clear()
    net.out, net.answer = [], lambda a: (200, {"ok": True, "result": []})
    ap = pn.sending.Services()
    ap.add(f"tgram://{BOT}/")
    ok = await ap.async_notify(title="Done", body="Benchy")
    check("not said to be sent", ok is False and len(net.out) == 1, net.out)
    net.answer = good


async def unchecked(net):
    print("verify=no: no certificate is checked, for that address only")
    for form, want in (
            ("ntfys://h.example.com/t?", 1),
            ("gotifys://h.example.com/tokentokentok?", 1),
            ("jsons://h.example.com/x?", 1),
            ("barks://h.example.com/key?", 1),
            ("mailtos://me:pw@h.example.com?to=a@x.example&", 0)):
        for no in (True, False):
            line = pn.sending.Services()
            from pushraker import oldforms
            line.add(oldforms.ours(form + ("verify=no" if no else "x=y"))[0])
            net.out, net.verify = [], None
            ok = await line.async_notify(title="Done", body="Benchy")
            got = net.verify == "CERT_NONE" or net.verify == 0 if want else \
                "unchecked" in net.out[0]["security"]
            check(f"{form[:30]} {'verify=no' if no else 'without'}",
                  ok and got is no, (ok, net.verify, net.out))


async def main():
    logging.getLogger().addHandler(logging.NullHandler())
    with wire.Net() as net:
        net.answer = good
        for form, want in FORMS:
            tp.reset_world()
            warned = []
            server = tp.Server()
            server.host = type("Moonraker", (), {
                "add_warning": lambda _me, text: warned.append(text)})()
            key = "complete_email" if form.startswith("mailto") else "complete"
            c = pn.PushNotifications(tp.Config(server, {
                "name": "U1", "started": "none, ntfy://10.0.0.9/x",
                key: "none, " + form}))
            net.out = []
            dests = c.rows["complete"][1] if "complete" in c.rows else []
            sent = [await d.ap.async_notify(title="Done", body="Benchy")
                    for d in dests]
            out = [str(x) for x in net.out]
            check(form[:60], all(sent) and len(out) == len(want) and all(
                part in o for parts, o in zip(want, out) for part in parts)
                and "started" in c.rows, (sent, out))
            check("...said, if it isn't sent, without a token in it",
                  len(warned) == (not want) and "pw" not in str(warned)
                  and "TIiaj" not in str(warned), warned)
        await limits(net)
        await told_once(net)
        await no_owner(net)
        await unchecked(net)
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    code = asyncio.run(main())
    sys.stdout.flush()
    os._exit(code)
