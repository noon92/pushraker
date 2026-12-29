#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Addresses written by hand in moonraker.conf, in the forms the versions up
to 0.5.0b4 took: each still sends, and where to (oldforms.py).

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
         "'to': ['me@gmail.com']", "Apprise <me@gmail.com>")]),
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
    # Nothing Pushraker sends to: only that one isn't sent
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
    if "/v2/send" in asked["to"]:
        return 201, {"timestamp": "1"}
    return 200, {"ok": True, "code": 200, "id": "1", "ts": "1.2",
                 "room_id": "!r:example.com", "event_id": "$1"}


async def main():
    logging.getLogger().addHandler(logging.NullHandler())
    with wire.Net() as net:
        net.answer = good
        for form, want in FORMS:
            tp.reset_world()
            key = "complete_email" if form.startswith("mailto") else "complete"
            c = pn.PushNotifications(tp.Config(tp.Server(), {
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
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    code = asyncio.run(main())
    sys.stdout.flush()
    os._exit(code)
