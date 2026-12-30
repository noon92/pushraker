#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Emails, webhooks, addresses written by hand and who has a notification
already: what a user relies on and no other test asks for (each was found by
breaking it on purpose).

  python3 tests/test_unnoticed_mail.py"""

import contextlib
import email
import json
import logging
import os
import socket
import ssl
import sys
import tempfile
import threading
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
for k in list(os.environ):
    if k.lower().endswith("_proxy") or k.endswith("_CA_BUNDLE"):
        del os.environ[k]
from pushraker import (arrived, mailsend, mqtt, oldforms,  # noqa: E402
                       sending, servicesend, web, webhooksend)

assert webhooksend.SCHEMA in sending.SENDERS
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(("  ok    " if ok else "  FAIL  ") + name
          + ("" if ok else f": {detail!r}"))


@contextlib.contextmanager
def post(says=lambda word, line, nth: None):
    """A mail server. says(word, line, how many emails so far): its answer
    ("": it hangs up; None: the usual one). Its port, and the emails: (to,
    text)."""
    s = socket.create_server(("127.0.0.1", 0))
    mails = []

    def one(k):
        f, to = k.makefile("rb"), []

        def say(word, line, usual):
            said = says(word, line, len(mails))
            said = usual if said is None else said
            if not said:
                raise OSError
            k.sendall(said.encode() + b"\r\n")
        with contextlib.suppress(OSError), k:
            say("HELLO", "", "220 hi")
            while True:
                line = f.readline().decode()
                if not line:
                    return
                word = line[:4].upper()
                if word == "MAIL":
                    to = []
                if word == "RCPT":
                    to.append(line[line.index("<") + 1:line.index(">")])
                if word == "DATA":
                    say("DATA", line, "354 go")
                    text = b""
                    while not text.endswith(b"\r\n.\r\n"):
                        text += f.readline()
                    mails.append((to, email.message_from_bytes(text[:-5])))
                    say("END", "", "250 ok")
                else:
                    say(word, line, "250 ok")

    def run():
        with contextlib.suppress(OSError):
            while True:
                threading.Thread(target=one, args=(s.accept()[0],),
                                 daemon=True).start()
    threading.Thread(target=run, daemon=True).start()
    try:
        yield s.getsockname()[1], mails
    finally:
        s.close()


def send(url, picture=None, headers=None, record=None, title="T"):
    ap = sending.Services()
    assert ap.add(url), url
    ap[0].headers = headers or {}
    record = record or arrived.Record()
    record.attempt(ap, bool(picture))
    return arrived.sending(ap[0], ap[0].send, (), dict(
        body="b", title=title, attach=[picture] if picture else None)), record


def mail_url(port, to="b@example.org", more=""):
    return f"mailto://127.0.0.1:{port}?from=a@example.org&to={to}{more}"


def test_mail():
    print("Emails")
    with post() as (port, mails):
        ok, _ = send(mail_url(port, "b@x.org,c@x.org,B@x.org"),
                     headers={"In-Reply-To": "<1@x>\r\n <2@x>\nBcc: e@x"},
                     title="Fertig \u2705")
        check("an address that is there twice gets one", ok and
              [m[0][0].lower() for m in mails] == ["b@x.org", "c@x.org"],
              [m[0] for m in mails])
        ids = [m[1].get_all("Message-ID") for m in mails]
        check("each its own ID, and one only (some servers refuse two)",
              all(len(x) == 1 for x in ids) and ids[0] != ids[1], ids)
        check("a line's end in a header makes no header of its own",
              mails[0][1]["Bcc"] is None, mails[0][1].items())
        said = str(email.header.make_header(email.header.decode_header(
            mails[0][1]["Subject"])))
        check("a subject with an emoji", said == "Fertig \u2705", said)
    with post(lambda w, *_: "" if w == "QUIT" else None) as (port, mails):
        ok, _ = send(mail_url(port))
        check("a server that hangs up at QUIT: sent, once", ok is True
              and len(mails) == 1, (ok, len(mails)))
    with tempfile.NamedTemporaryFile(suffix=".jpg") as pic:
        for said, what in (("450 busy", ["later"]), ("451 busy", ["later"]),
                           ("421 busy", ["later"]),
                           ("552 too big", ["picture"])):
            with post(lambda w, *_: said if w == "END" else None
                      ) as (port, _m):
                _, record = send(mail_url(port), picture=pic.name)
            check(f"{said}: " + ("not sent without its picture for that"
                                 if what == ["later"] else
                                 "perhaps for its picture"),
                  record.failures == what, record.failures)
    with post(lambda w, *_: "250-x\r\n" * 5000 + "250 x" if w == "EHLO"
              else None) as (port, mails):
        ok, _ = send(mail_url(port))
        check("an answer without an end is given up", ok is False
              and not mails, ok)
    for mode, port in (("ssl", 465), ("starttls", 587)):
        a = mailsend.account(sending.read(
            f"mailtos://u:p@mail.example.org?mode={mode}&from=a@x.org"))
        check(f"{mode} without a port: {port}", a.port == port, a)
    with mock.patch.object(web, "certificates", return_value="/list"), \
            mock.patch.object(web.ssl, "create_default_context") as new:
        web.context(True)
        load = new.return_value.load_verify_locations
        check("a printer without a list of certificates: certifi's is asked "
              "too", "/list" in [c[0][0] for c in load.call_args_list],
              load.call_args_list)


def test_who():
    print("Who has it already")
    record = arrived.Record()
    record.failures = ["never", "later"]
    check("one can still get it: tried again", not record.over)
    record.failures = ["never", "never"]
    check("nobody can: over", record.over)
    service = arrived.Service(record)
    for _ in range(4):
        record.unsure = True
        arrived.unsure_too_often(service, "slow")
        # (the next one says no: that is no "may be there")
        gone = arrived.unsure_too_often(service, "other")
    check("one who gives no answer doesn't count for the next",
          not gone and "other" not in service.unsure, service.unsure)
    record.unsure = True
    record.attempt([], False)
    check("each attempt starts afresh", record.unsure is False)
    service.done.add(("mail", "b@x.org"))
    record.missed["c@x.org"] = "550 no"
    kept = record.moved(True)
    check("an email's recipients changed: who has it still does, who "
          "couldn't get it may", kept is record and not record.missed,
          record.missed)
    record.arrived = True
    check("another channel has nothing yet",
          record.moved(False) is not record
          and not record.moved(False).arrived)


def test_webhook():
    print("Webhooks")
    asked = []

    def request(method, url, **kw):
        asked.append(dict(kw, method=method))
        return web.Response(200, {}, b"ok", url)
    with mock.patch.object(web, "request", request):
        ok = send("jsons://h/x?method=put&verify=no&%2BContent-Type="
                  "text/x&%2BX-Key=K")[0]
        got = asked[-1]
        check("PUT is a PUT", ok and got["method"] == "PUT", got)
        check("headers of the user's own, in place of ours",
              got["headers"].get("Content-Type") == "text/x"
              and got["headers"].get("X-Key") == "K", got)
        check("a server whose certificate isn't checked",
              got.get("verify") is False, got)
        send("jsons://h/x")
        check("...the next one's is", asked[-1].get("verify", True) is True)


def test_after_unchecked():
    print("Home Assistant and MQTT")
    seen = []

    def request(method, url, **kw):
        seen.append(kw)
        return web.Response(200, {}, b"[]", url)
    at = "psvc://h/homeassistant?at=https://h&key=k&to=notify.x&group=P"
    btn = json.dumps([[f"b{n}", f"http://p/{n}"] for n in range(4)])
    with mock.patch.object(web, "request", request):
        send(at + "&verify=no&btn=" + btn.replace("&", "%26"))
        data = seen[-1]["json"]["data"]
        check("three buttons (Android shows no more)",
              len(data["actions"]) == 3, data)
        check("not checked, as it was asked", seen[-1].get("verify") is False)
    check("what this thread sends next is checked again",
          not getattr(servicesend._unchecked, "tls", {}),
          vars(servicesend._unchecked))
    bad = ssl.SSLCertVerificationError(1, "self-signed certificate")
    bad.verify_code = 18
    late = ssl.SSLCertVerificationError(1, "expired")
    late.verify_code = 10
    for e, again in ((bad, False), (late, True)):
        job = servicesend.Job("mqtt", "mqtts://h:8883", "", "t", "", "",
                              "default", "P", [], "T", "b", None)
        with mock.patch.object(mqtt, "send", side_effect=e):
            try:
                servicesend.deliver(job)
                got = None
            except servicesend.Fail as x:
                got = x.again
        check(f"MQTT, {e.strerror}: {'tried again' if again else 'final'}",
              got is again, got)


def test_old():
    print("Addresses written by hand")
    for old, want in (
            ("bark://h/key?level=timeSensitive", "prio=high"),
            ("bark://h/key?level=critical", "prio=max"),
            ("bark://h/key?level=passive", "prio=low"),
            ("mqtt://h/t", "at=mqtt%3A%2F%2Fh%3A1883"),
            ("mqtts://h/t", "at=mqtts%3A%2F%2Fh%3A8883"),
            ("mqtts://h:99/t", "at=mqtts%3A%2F%2Fh%3A99"),
            ("signal://h/+15550000001", "to=%2B15550000001")):
        new = oldforms.ours(old)
        check(f"{old}: {want}", len(new) == 1 and want in new[0], new)


if __name__ == "__main__":
    logging.getLogger().addHandler(logging.NullHandler())
    logging.getLogger().setLevel(100)
    for t in (test_mail, test_who, test_webhook, test_after_unchecked,
              test_old):
        t()
    print(f"{passed} passed, {failed} failed")
    sys.stdout.flush()
    os._exit(1 if failed else 0)
