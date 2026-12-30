#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The MQTT destination: its settings, and what arrives at a broker
(tests/mqtt_broker.py, a stand-in that refuses a packet that isn't as the
standard has it).

  python3 tests/test_mqtt.py
"""

import asyncio
import datetime
import json
import logging
import os
import socket
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mqtt_broker  # noqa: E402
import test_pushraker as tp  # noqa: E402
from pushraker import i18n, mqtt, scrub, services, servicesend  # noqa: E402

pn, st = tp.pn, tp.pn.cfgmod
sending = pn.sending
_passes = _failures = 0
SAID = []
FIELDS = list(servicesend.MQTT_FIELDS)
JPEG = b"\xff\xd8\xff\xe0" + b"p" * 200000


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}" + (f": {detail}" if detail != "" else ""))


class Heard(logging.Handler):
    def emit(self, r):
        SAID.append(r.getMessage())


logging.getLogger("pushraker.send").addHandler(Heard())
logging.getLogger("pushraker.send").setLevel(logging.INFO)


def dest(server, **more):
    d = st.new_destination("mqtt", "d1")
    d.update(dict(service_server=mqtt.address(server) or server,
                  service_channel="pushraker/u1",
                  service_user="ha", secret="let-me-in"), **more)
    return d


def view(d):
    return st.view(dict(st.defaults("U1"), enabled=True, destinations=[d]), d)


def problem(d):
    v = view(d)
    return services.problem(v, st.addresses.server), v


def url(d, prio="high"):
    return st.row_url(view(d), "paused", prio, st.Env())


def go(d, body="{}", title="Paused", pic=None):
    SAID.clear()
    ap = sending.Services()
    assert ap.add(url(d))
    ok = bool(ap.notify(title=title, body=body, attach=pic))
    return ok, pn.short_cause(list(SAID))


def test_settings():
    print("Its settings")
    for typed, kept in (
            ("192.168.1.30", "mqtt://192.168.1.30:1883"),
            ("broker.local:1884/", "mqtt://broker.local:1884"),
            ("mqtts://broker.local", "mqtts://broker.local:8883"),
            ("broker.local:8883", "mqtts://broker.local:8883"),
            ("tcp://[fd00::1]", "mqtt://[fd00::1]:1883")):
        wrong, v = problem(dest(typed))
        check(f"{typed}: {kept}", wrong is None
              and v["service_server"] == kept, (wrong, v["service_server"]))
    for typed in ("", "http://192.168.1.30:8123", "a b", "mqtt://u:p@x",
                  "192.168.1.30:0", "192.168.1.30:99999"):
        wrong, _ = problem(dest(typed))
        check(f"{typed!r} isn't a broker's address", wrong is not None
              and wrong[1] == "service_server", wrong)
    for topic, good in (("printers", True), ("a/b c/d", True), ("a/+", False),
                        ("a/#", False), ("$SYS/x", False), ("/a", True),
                        ("a/", True), ("a" * 300, False)):
        check(f"topic {topic[:12]}: {'fine' if good else 'said'}",
              services.channel_ok("mqtt", topic) == good)
    check("no login needed", problem(dest("h", service_user="",
                                          secret=""))[0] is None
          and services.ready(view(dest("mqtt://h:1883", service_user="",
                                       secret=""))))
    check("a password without its user name is said",
          problem(dest("h", service_user=""))[0][1] == "service_user")
    check("no topic: not ready", not services.ready(view(dest(
        "mqtt://h:1883", service_channel=""))))
    check("typed without mqtt://: the same broker as the stored one, so "
          "its password stays", st.secret_scope(view(dict(dest("h"),
              service_server="Broker.local"))) == st.secret_scope(view(
                  dest("mqtt://broker.local:1883"))))
    for typed in ("192.168..30", ".local", "x" * 64 + ".local"):
        check(f"{typed[:12]!r}: said, not only a send that fails",
              problem(dest(typed))[0] is not None)
    s = dict(st.defaults("U1"), enabled=True, dest_channels={"d1": "a/b"})
    old = dest("h1", secret_for="mqtt|h1")
    s["destinations"] = [old]
    sent = {k: v for k, v in old.items() if k not in st.SECRET_FIELDS}

    def saved(**kw):
        return st.validate_destinations([dict(sent, **kw)], [old], s)[0]
    got = saved(service_user="")
    check("its user name emptied: no login any more, not a problem",
          not got.get("problem") and not got["secret"], got)
    check("...as it was: its password stays", saved()["secret"]
          == "let-me-in")
    # An encrypted address that no longer is
    old = saved(service_server="mqtts://h1:8883", secret="let-me-in")
    check("entered for mqtts://: kept there", old["secret"] == "let-me-in"
          and saved(service_server="mqtts://h1")["secret"] == "let-me-in",
          old)
    for typed in ("mqtt://h1", "h1", "mqtt://h1:1883"):
        got = saved(service_server=typed)
        check(f"...{typed}: asked for again, never sent unencrypted",
              not got["secret"] and got["problem_field"] == "secret"
              and "no longer encrypted" in got["problem"], got)
    got = saved(service_server="mqtt://h1", secret="let-me-in")
    check("...entered again: used", got["secret"] == "let-me-in"
          and not got.get("problem"), got)
    old = got
    got = saved(service_server="mqtts://h1")
    check("from mqtt:// to mqtts://: kept", got["secret"] == "let-me-in",
          got)
    old = dest("mqtts://h1", secret_for="mqtt|h1|encrypted")
    kept = dict(old, service_server="mqtt://h1:1883")
    st._check_scopes(kept)
    check("...changed by hand in the file: dropped too", not kept["secret"]
          and old["secret"], kept)
    check("a user name without its password (a restored one) is said",
          problem(dest("h", secret=""))[0][1] == "secret")
    d = services.describe()["mqtt"]
    check("its form: broker, user name, password; the last two optional",
          [(f["key"], f["optional"]) for f in d["fields"]] == [
              ("service_server", False), ("service_user", True),
              ("secret", True)], d)


def test_private():
    print("Its login and topic in a log or a diagnostics file")
    s = dict(st.defaults("U1"), dest_channels={"d1": "casa/printer7"})
    s["destinations"] = [dest("broker.example.net", service_user="maker7x",
                              secret="ab,cd,ef,9", service_channel="casa")]
    s["destinations"].append(dest("h", service_user="abcdefgh"))
    known = scrub.settings_literals(s)
    line = "maker7x abcdefgh ab,cd,ef,9 broker.example.net casa/printer7"
    out = scrub.scrub_text(line, known)
    check("user name, password, broker and topic are taken out",
          not any(x in out for x in line.split()), out)
    out = scrub.scrub_data(s["destinations"][0], known)
    check("...and by their names", "casa" not in str(out), out)


def test_send():
    print("What a broker gets")
    b = mqtt_broker.Broker()
    pic = os.path.join(tempfile.mkdtemp(), "p.jpg")
    with open(pic, "wb") as f:
        f.write(JPEG)
    said = {"event": "paused", "title": "⏸️ x", "message": 'a "b"\nc',
            "state": "paused", "progress": 42}
    ok, why = go(dest(b.address), json.dumps(said, ensure_ascii=False),
                 pic=pic)
    check("sent", ok, why)
    check("the picture first, on its own topic; neither retained",
          [(t, r) for t, _p, r in b.messages] == [
              ("pushraker/u1/picture", False), ("pushraker/u1", False)]
          and b.messages[0][1] == JPEG and not b.retained, b.messages[1:])
    got = json.loads(b.messages[-1][1])
    check("every field is there, null when it isn't known",
          list(got) == FIELDS and got["reason"] is None, got)
    check("...what was said as it was", {k: got[k] for k in said} == said
          and got["priority"] == "high" and got["printer"] == "U1"
          and got["picture"] == "pushraker/u1/picture", got)
    check("...a time with its zone", datetime.datetime.fromisoformat(
        got["time"]).tzinfo is not None)
    ok, why = go(dest(b.address), "just a test", "Test")
    got = json.loads(b.messages[-1][1])
    check("Send Test's plain text: a message too", ok and got["event"]
          == "test" and got["message"] == "just a test"
          and got["title"] == "Test" and got["picture"] is None, got)
    ok, why = go(dest(b.address), json.dumps(said) + "\n(no image)")
    got = json.loads(b.messages[-1][1])
    check("sent again without its picture: the same notification, with the "
          "line that says so", ok and got["event"] == "paused"
          and got["message"] == 'a "b"\nc\n(no image)', got)
    for _ in range(100):
        if b.kinds[-1] == 14:       # (the broker reads the goodbye)
            break
        time.sleep(.02)
    check("logged in, and every packet as the standard has it",
          set(b.logins) == {("ha", "let-me-in")} and not b.wrong
          and b.kinds[-1] == 14, (b.logins, b.wrong))
    big = os.path.join(os.path.dirname(pic), "big.jpg")
    with open(big, "wb") as f:
        f.write(b"x" * (mqtt.PICTURE_MAX + 1))
    n = len(b.messages)
    ok, _ = go(dest(b.address), pic=big)
    check("a picture too large: the message without it", ok
          and len(b.messages) == n + 1
          and json.loads(b.messages[-1][1])["picture"] is None)
    # (Mosquitto from 2.1 on hangs up at one over 2 MB)
    b3 = mqtt_broker.Broker()
    b3.most = 2_000_000
    with open(big, "wb") as f:
        f.write(b"x" * 3_000_000)
    ok, _ = go(dest(b3.address), json.dumps(said), pic=big)
    got = json.loads(b3.messages[-1][1]) if b3.messages else {}
    check("one too large for the broker: the message at once, and it says so",
          ok and len(b3.messages) == 1 and got["picture"] is None
          and len(got["message"]) > len(said["message"]), (ok, got))
    b3.stop()
    ok, why = go(dest(b3.address), json.dumps(said), pic=big)
    check("...with the broker gone: that is the reason", not ok
          and "large" not in str(why), why)
    b2 = mqtt_broker.Broker(password=" let me in  ")
    ok, why = go(dest(b2.address, secret=" let me in  "))
    check("a password with spaces at its ends arrives as it was typed", ok
          and b2.logins == [("ha", " let me in  ")], (b2.logins, why))
    b2.stop()
    ok, why = go(dest(b.address, secret="wrong"))
    check("a wrong password: said, and not tried again", not ok
          and why == i18n.t(services.CAUSES["login"], i18n.ENGLISH)
          and services.is_final(why), why)
    b.stop()
    ok, why = go(dest(b.address))
    check("nothing there: tried again", not ok and why
          and not services.is_final(why), why)
    b = mqtt_broker.Broker(user="")
    ok, why = go(dest(b.address, service_user="", secret=""))
    check("a broker without a login", ok and b.logins == [("", "")], why)
    b.acks = False
    was, mqtt.ANSWER_TIMEOUT = mqtt.ANSWER_TIMEOUT, .3
    ok, why = go(dest(b.address, service_user="", secret=""))
    check("a message the broker doesn't confirm isn't called sent",
          not ok and not services.is_final(why), why)
    b.deaf = True
    ok, why = go(dest(b.address))
    check("a broker that doesn't answer", not ok, why)
    mqtt.ANSWER_TIMEOUT = was
    b.stop()
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(5)

    def web():
        while True:
            try:
                c, _ = s.accept()
            except OSError:
                return
            c.recv(1000)
            c.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")
            c.close()
    threading.Thread(target=web, daemon=True).start()
    ok, why = go(dest(f"mqtt://127.0.0.1:{s.getsockname()[1]}"))
    check("another program at the address is said", not ok and why
          == i18n.t(services.CAUSES["odd"], i18n.ENGLISH), why)
    s.close()
    folder = tempfile.mkdtemp()
    b = mqtt_broker.Broker(cert=mqtt_broker.certificate(folder))
    ok, why = go(dest(f"mqtts://127.0.0.1:{b.port}"))
    check("a certificate nobody trusts: said, and no password sent", not ok
          and why == i18n.t(services.CAUSES["certificate"], i18n.ENGLISH)
          and not b.logins, (why, b.logins))
    b.stop()
    check("no password in what is logged",
          not any("let-me-in" in x for x in SAID), SAID)


async def test_from_a_print():
    print("A real notification")
    b = mqtt_broker.Broker()
    tp.reset_world()
    server, c = tp.make({"timezone": "Asia/Tokyo"}, {})
    ap = sending.Services()
    ap.add(url(dest(b.address), "max"))
    c.rows["paused"] = ("Paused", [pn.Destination("mqtt", ap, False, "MQTT")])
    try:
        tp.STATE["print_stats"] = tp.ps(
            "paused", "sub/Big part.gcode", print_duration=600.,
            total_duration=700., info={"current_layer": 12,
                                       "total_layer": 240})
        tp.STATE["virtual_sdcard"] = {"file_position": 50, "progress": .5,
                                      "file_size": 100}
        c._status["print_stats"].update(tp.STATE["print_stats"])
        c._status["virtual_sdcard"] = dict(tp.STATE["virtual_sdcard"])
        c._job_filename = "sub/Big part.gcode"
        ok = await c._send("paused", "⏸️ U1 paused", "Big part\nOut",
                           event={"reason": "Filament ran out",
                                  "fault": {"code": "0002-0523"}})
        await tp.came(lambda: b.messages, 5.)
        got = json.loads(b.of("u1")[-1])
        check("sent, with the print it is about", ok and got["event"]
              == "paused" and got["state"] == "paused"
              and got["file"] and got["layer"] == 12
              and got["layers"] == 240 and got["priority"] == "max", got)
        check("...why, and the error's code", got["reason"]
              == "Filament ran out" and got["code"] == "0002-0523", got)
        check("...times in the printer's time zone",
              got["time"].endswith("+09:00") and (
                  got["eta"] is None or got["eta"].endswith("+09:00")), got)
        check("...and its text", got["title"] == "⏸️ U1 print paused"
              and got["message"].startswith("sub/Big part"), got)
        # The print-end macros tell it while Klipper still says "printing"
        c._status["print_stats"].update(state="printing")
        for rid, event, state in (("complete", {"object": "Lid"}, "printing"),
                                  ("complete", {}, "complete"),
                                  ("cancelled", {}, "cancelled")):
            c.rows[rid] = c.rows["paused"]
            n = len(b.messages)
            await c._send(rid, "x", "Big part", event=event)
            await tp.came(lambda: len(b.messages) > n, 5.)
            got = json.loads(b.of("u1")[-1])
            check(f"{rid} {event or ''}: {state}, and only a print that runs "
                  "has a layer and an ETA", got["event"] == rid
                  and got["state"] == state and got["file"]
                  and (got["layer"] is None) == (got["progress"] is None)
                  == (state != "printing")
                  and (state == "printing" or got["eta"] is None), got)
        # (Klipper shows the end before it is sent: its file all the same)
        c._status["print_stats"].update(state="complete")
        n = len(b.messages)
        await c._send("complete", "x", "Big part")
        await tp.came(lambda: len(b.messages) > n, 5.)
        got = json.loads(b.of("u1")[-1])
        check("...sent a moment later: with the file too", got["file"]
              == "sub/Big part" and got["state"] == "complete", got)
        c._status["print_stats"].update(state="printing")
        for rid, name in (("progress_25", "progress"),
                          ("macro_high", "macro"),
                          ("custom_progress_25", "custom_progress_25")):
            c.rows[rid] = c.rows["paused"]
            n = len(b.messages)
            await c._send(rid, "x", "Big part")
            await tp.came(lambda: len(b.messages) > n, 5.)
            got = json.loads(b.of("u1")[-1])["event"]
            check(f"{rid}: the event is {name}, as the docs have it",
                  got == name, got)
        check("the broker saw nothing wrong", not b.wrong, b.wrong)
    finally:
        await c.close()
        b.stop()


async def test_print_it_is_about():
    print("The print a message is about")
    b = mqtt_broker.Broker()
    tp.reset_world()
    server, c = tp.make({}, {})
    ap = sending.Services()
    ap.add(url(dest(b.address)))
    for rid in ("complete", "progress_50", "macro_high"):
        c.rows[rid] = ("", [pn.Destination("mqtt", ap, False, "MQTT")])

    def world(state, name, done, layer):
        tp.STATE["print_stats"] = tp.ps(
            state, name, print_duration=600., total_duration=700.,
            info={"current_layer": layer, "total_layer": 240})
        tp.STATE["virtual_sdcard"] = {"file_position": 1, "progress": done,
                                      "file_size": 100}
        c._status["print_stats"].update(tp.STATE["print_stats"])
        c._status["virtual_sdcard"] = dict(tp.STATE["virtual_sdcard"])
        c._job_filename = name

    async def said(rid, **kw):
        n = len(b.messages)
        await c._send(rid, "T", "text", **kw)
        await tp.came(lambda: len(b.messages) > n, 5.)
        return json.loads(b.of("u1")[-1])
    try:
        c._job_number = 1
        world("complete", "A.gcode", 1., 240)
        got = await said("complete", filename="A.gcode", of_job=1)
        check("Print complete names its file", got["file"] == "A", got)
        check("no time zone set: the time has one all the same",
              datetime.datetime.fromisoformat(got["time"]).tzinfo
              is not None, got["time"])

        async def next_began():
            # (the queue's next print, while the camera takes its time)
            c._job_number = 2
            world("printing", "B.gcode", .02, 1)
        got = await said("complete", filename="A.gcode", of_job=1,
                         picture=next_began)
        check("the queue's next print has begun: none of its values",
              got["file"] == "A" and [got[k] for k in (
                  "progress", "layer", "layers", "eta")] == [None] * 4, got)
        got = await said("progress_50")
        check("a progress mark is \"progress\"", got["event"] == "progress"
              and got["file"] == "B" and got["layer"] == 1, got)
        got = await said("macro_high")
        check("an incoming notification is \"macro\"",
              got["event"] == "macro", got)
    finally:
        b.stop()


async def test_without_picture():
    print("A picture that doesn't get there")
    b = mqtt_broker.Broker()
    tp.reset_world()
    server, c = tp.make({"timezone": "Asia/Tokyo"}, {})
    ap = sending.Services()
    ap.add(url(dest(b.address), "max"))
    d = pn.Destination("mqtt", ap, False, "MQTT")
    c.rows["paused"] = ("snapshot", [d])
    shot = os.path.join(tempfile.mkdtemp(), "shot.jpg")
    with open(shot, "wb") as f:
        f.write(JPEG)

    async def image(*a, **k):
        return shot
    c._image = image
    real, tries = mqtt.send, []

    def send(*a):
        tries.append(len(a[3]))
        if len(a[3]) > 1:       # (as long as it comes with its picture)
            raise OSError("cut off")
        real(*a)
    was, pn.SEND_RETRY_DELAYS = pn.SEND_RETRY_DELAYS, (.01, .01, .01, .01)
    mqtt.send = send
    try:
        ok = await c._send("paused", "U1 paused", "Out of filament",
                           event={"reason": "Filament ran out"})
        await tp.came(lambda: b.messages, 5.)
        got = json.loads(b.of("u1")[-1])
        check("sent without it, and still the same data", ok
              and got["event"] == "paused" and got["picture"] is None
              and "Filament ran out" in got["message"]
              and got["reason"] == "Filament ran out", (tries, got))
        del tries[:], b.messages[:]
        # (the send's own picture is deleted once it is done with)
        shot = os.path.join(tempfile.mkdtemp(), "test.jpg")
        with open(shot, "wb") as f:
            f.write(JPEG)
        sent = await c._test_out(ap, "mqtt", pn.SendLog.tag(ap), "Test",
                                 json.dumps({"event": "paused",
                                             "message": "Out"}), shot, [])
        await tp.came(lambda: b.messages, 5.)
        got = json.loads(b.of("u1")[-1])
        check("Send Test without it too", sent[0] and tries == [2, 1]
              and got["event"] == "paused" and got["message"] == "Out", got)
    finally:
        mqtt.send, pn.SEND_RETRY_DELAYS = real, was
        await c.close()
        b.stop()


def main():
    test_settings()
    test_private()
    test_send()
    asyncio.run(test_from_a_print())
    asyncio.run(test_print_it_is_about())
    asyncio.run(test_without_picture())
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
