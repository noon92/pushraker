#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""pushraker.scrub: private data out of diagnostics, by what it looks
like; and what a port needs left alone (dates, decimals, G-code, bed
meshes, versions, object names).

  python3 tests/test_scrub.py
"""

import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from pushraker import scrub as S  # noqa: E402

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


def gone(name, text, *private):
    out = S.scrub_text(text)
    check(name, not any(p in out for p in private), out)


def kept(name, text):
    out = S.scrub_text(text)
    check(name, out == text, out)


def run_settings_scrub_tests():
    """Pushraker's own settings, as a diagnostics file has them: the file
    itself, and as JSON."""
    import json
    from pushraker import settings as st
    s = st.defaults("U1")
    private = {
        "server": "https://ntfy.myhome.net", "topic": "johnstopic",
        "username": "johnny", "pushover_user": "uQiRzpo4DXghDmr9QzzfQu27cmV",
        "pushover_device": "johnsphone", "telegram_chat": "-1001234567",
        "gotify_server": "https://g.myhome.net:8443",
        "discord_user": "123456789012345678",
        "discord_mention": "role:223456789012345678",
        "email_host": "mail.myhome.net", "email_username": "johnny",
        "email_from": "john@example.net", "email_to": "jane@example.net",
        "secret": "s3cr3t!pw", "email_password": "hunter2 pw",
        "webhook_url": "https://hooks.myhome.net/in?key=wk1234",
        "service_balance": "https://left.myhome.net/of?acct=johnsacct",
        "service_extra": "password=johnsword; pin=77j1; say=Blue johncat; test=false"}
    for i, kind in enumerate(st.DEST_TYPES):
        s["destinations"].append(dict(st.new_destination(kind, f"d{i}",
                                                         f"N{i}"), **private))
    s.update(remote_host="u1.tail12ab.ts.net",
             printer_url="http://u1.tail12ab.ts.net:8080/",
             dest_channels={"d0": "johnstopic", "d3": "-1001234567"},
             system_channels={"d0": "johnssystem"},
             plugin_links={"ace": "http://10.0.0.3:80/a?pw9x"},
             hooks=[{"name": "ha", "key": "hk" * 20}])
    s["buttons"]["custom"] = [{"id": "c1", "name": "Bed", "url":
                               "http://10.0.0.2/x?pw=hunter2&k=abc123#t=zz9"}]
    s["templates"] = {"complete": {
        "topic": "johnother", "contents": "At u1.tail12ab.ts.net now"}}
    words = ("john", "jane", "tail12ab", "myhome", "1001234567",
             "3456789012", "hunter2", "abc123", "zz9", "pw9x", "s3cr3t",
             "uQiRzpo", "hkhk", "10.0.0.", "77j1", "Blue")
    conf = "".join(st.section_lines(s))
    as_json = json.dumps({"settings": st.backup(s, "1", "")["settings"]},
                         indent=1)
    rec = "2026-12-24 REC " + json.dumps(
        [1.5, "settings", dict(json.loads(as_json)["settings"],
                               pad="x " * 300)])
    for name, text in (("pushraker.conf", conf), ("as JSON", as_json),
                       ("as one line", json.dumps(json.loads(as_json))),
                       ("as Python prints it", str(json.loads(as_json))),
                       ("in the recording", rec)):
        out = S.scrub_text(text)
        check(f"the settings, {name}: nothing private left",
              not [w for w in words if w in out],
              [(w, out[max(0, out.index(w) - 60):][:90])
               for w in words if w in out])
        check("...and what helps is", all(w in out for w in (
            "ntfy", "telegram", "gotify", "reconnect_minutes", "camera",
            "started", "Bed", "complete")))
    # The same words where nothing says what they are
    log = ("Reached u1.tail12ab.ts.net in 5 ms; topic is johnstopic, chat "
           "-1001234567; server ntfy.myhome.net answered johnny: s3cr3t!pw "
           "refused; hook " + "hk" * 20)
    out = S.scrub_text(log, S.settings_literals(s))
    check("in a log line, by the settings", not [w for w in words
                                                 if w in out], out)
    s2 = st.defaults("U1")
    s2["destinations"] = [dict(
        st.new_destination("ntfy", "d1"), topic="printer",
        server="https://ntfy.sh", username="admin", email_host="smtp.gmail.com")]
    s2["dest_channels"] = {"d1": "notifications", "d2": "u1"}
    check("...a common word isn't removed everywhere, nor a public server",
          S.settings_literals(s2) == [], S.settings_literals(s2))
    check("...no settings: none", S.settings_literals(None) == []
          and S.settings_literals({}) == [])
    for name, text, private_part in (
            ("an address's values", "http://10.1.1.1/x?q=abc&n=5#z", "abc"),
            ("a value with no name", "http://a.b.cd/x?Hunter", "Hunter"),
            ("behind a login", "http://me:pw@h.example.net/x?k=abc", "abc"),
            ("a webhook's id", "http://ha.lan/api/webhook/my-hook-id?a=zz1",
             "my-hook-id"),
            ("...with no host", "POST /api/webhook/my-hook-id", "my-hook-id"),
            ("...and what follows it", "http://ha.lan/api/webhook/x?a=zz1",
             "zz1"),
            ("a token in a path",
             "https://maker.ifttt.com/trigger/p/with/key/"
             "aB3dE5fG7hI9jK1lM3nO5pQ7", "aB3dE5"),
            ("a fragment's token", "https://h.example.net/#access=t0k", "t0k"),
            ("a list of names", '"recipients": ["bob", "al"], "x": ["y"]',
             "bob"),
            ("a dynamic DNS name", "ping johnhome.duckdns.org: ok",
             "johnhome")):
        gone(name, text, private_part)
    for name, text in (
            ("a camera's address", "http://127.0.0.1/webcam/?action=snapshot"
             "&width=640"),
            ("the printer's API", "http://127.0.0.1:7125/printer/objects/"
             "query?extruder1=temperature&print_stats"),
            ("a page's place", "http://localhost/#/settings"),
            ("a public page", "https://github.com/noon92/pushraker/blob/main/"
             "a.md#L120?x=1"),
            ("settings that are empty", '"topic": "", "username": ""'),
            ("a list of numbers", '"mesh": [[0.1, 0.2]], "names": ["a"]'),
            ("webhooks.py", 'File "klippy/webhooks.py", line 20')):
        kept(name, text)


def run_names_tests():
    """What the privacy review of 25 Dec 2026 found left in a download:
    names a log gives in another form than the settings have them."""
    from pushraker import settings as st
    print("names in another form than the settings have them")

    def by(dest, text, **settings):
        d = dict(st.new_destination(dest.pop("type"), "d1"), **dest)
        return S.scrub_text(text, S.settings_literals(
            dict(st.defaults("U1"), destinations=[d], **settings)))
    # An "Other" destination is one address: a log names its parts
    other = ("mailto://danalane:SeedMailPw9@mail.lane-family.example:1"
             "?to=sammy@lane-family.example&from=printer@lane-family."
             "example&format=markdown")
    for address, line, private in (
            (other, 'Connection error while submitting email to '
             '"mail.lane-family.example"', "lane-family"),
            (other, "SMTP login danalane refused, then sammy", "danalane"),
            (other, "SMTP login danalane refused, then sammy", "sammy"),
            ("gotify://gotify.lane-family.example:1/SeedGotifyTok12",
             "A Connection error occurred sending Gotify notification to "
             "gotify.lane-family.example.", "lane-family"),
            ("ncloud://dana:SeedNcPw77@cloud.lane-family.example:1/sammy",
             'A Connection error occurred with Nextcloud v21 Notify "sammy"',
             "sammy"),
            ("mqtt://dana:SeedMqPw77@broker.lane-family.example:1/home/lane"
             "/printer", "MQTT Connection Error received from "
             "broker.lane-family.example:1", "lane-family"),
            ("mqtt://dana:SeedMqPw77@broker.lane-family.example:1/home/lane"
             "/printer", "published to home/lane/printer", "lane"),
            ("json://dana:SeedJsPw77@hooks.lane-family.example:1/hook/"
             "SeedHookPath99", "posted to /hook/SeedHookPath99",
             "SeedHookPath99"),
            ("slack://T1JJ3T3L2/A1BRTD4JD/TIiajkdnlazkcOXrIdevi7FQ/#lanes",
             "Slack answered: channel_not_found (lanes)", "lanes")):
        out = by({"type": "apprise", "secret": address}, line)
        check(f"an Other address's part in a log line: {private}",
              private not in out, out)
    out = by({"type": "apprise", "secret": other},
             "printer notify format markdown: send to topic failed, "
             "printers general")
    check("...its ordinary words stay",
          out.count("<") == 0, out)
    # A channel as the service names it
    for kind, typed, line, private in (
            ("homeassistant", "notify.mobile_app_danas_iphone",
             "Home Assistant: no service mobile_app_danas_iphone",
             "danas_iphone"),
            ("slack", "https://lane.slack.com/archives/C0123ABCD/"
             "p1700000000123456", "Slack answered: not_in_channel C0123ABCD",
             "C0123ABCD"),
            ("matrix", "#printers:lane-family.example",
             "Matrix: can't reach lane-family.example", "lane-family")):
        out = by({"type": kind}, line, dest_channels={"d1": typed})
        check(f"a {kind} channel as the service names it", private not in
              out, out)
    # A Matrix server's answer names the account and the room
    for name, text, private in (
            ("account", "Matrix answered: User @dana.lane:lane-family."
             "example not in room", "dana.lane"),
            ("room", "not in room !QxSeedRoomZk:lane-family.example (None)",
             "QxSeedRoomZk"),
            ("alias", "Room alias #printers:lane-family.example:8448 not "
             "found", "lane-family"),
            ("account as a JSON value",
             '{"mxid": "@dana.lane:matrix.lane-family.example"}', "dana")):
        gone(f"a Matrix {name}", text, private)
    out = S.scrub_text("User @dana.lane:lane-family.example not in room",
                       ["lane-family.example"])
    check("...also with its server in the settings", "dana" not in out, out)
    for text in ("Matrix room must look like #printer:example.com",
                 "retry #3: done", "see issue #12: fixed in 0.5.1",
                 "pin: !PA1", "at 12:30:05.250", "SET_PIN PIN=led VALUE=1",
                 "[pushraker] complete: sent (ntfy:0+slack:1)"):
        kept(f"not a Matrix name: {text}", text)
    # A line of a config taken out with a # and no space isn't one
    conf = ("[gcode_macro X]\n#variable_x:printer.toolhead\n"
            "  #include:foo.cfg\n##other:foo.cfg\n$x:foo.bar\n"
            "dir_pin: !EBBCan:gpio5\n")
    kept("config lines that only look like a Matrix name", conf)
    for name, text, private in (
            ("account with a = in it", "User @dana=lane:lane-family.example",
             "dana"),
            ("account after a =", "$x=@dana:lane-family.example", "dana"),
            ("account at an address in numbers", "User @eve:10.0.0.5:8448",
             "eve"),
            ("room in a file of many lines",
             "a\nroom !QxSeedRoomZk:lane-family.example\n", "QxSeed"),
            ("alias in a file of many lines",
             "a\n10:00 #printers:lane-family.example\n", "lane"),
            ("event", "event $15123seed:lane-family.example", "15123seed")):
        gone(f"a Matrix {name}", text, private)
    # A server whose name has no dot: by the Matrix destination's settings
    said = ("not in room !Qx:synapse, @bob:synapse:8448, #farm:synapse; PUT "
            "/_matrix/client/v3/rooms/%21QxSeed%3Asynapse/send refused")
    pins = "dir_pin: !toolhead:PB3 on synapse:8008, !Qx:synapsed"
    for name, dest, more in (
            ("its server", {"type": "matrix",
                            "service_server": "http://synapse:8008"}, {}),
            ("its room", {"type": "matrix",
                          "service_channel": "#farm:synapse"}, {}),
            ("its channel for a printer", {"type": "matrix"},
             {"dest_channels": {"d1": "!abcdefgh:synapse"}}),
            ("an Other address", {"type": "custom", "secret":
                                  "matrix://dana:SeedPw77@synapse/#farm"},
             {})):
        out = by(dict(dest), said, **more)
        check(f"a Matrix server with no dot, by {name}: its ids are gone",
              not [w for w in ("Qx", "bob", "farm") if w in out]
              and "refused" in out, out)
        out = by(dict(dest), pins, **more)
        check("...and a board's pins stay", "!toolhead:PB3" in out
              and "!Qx:synapsed" in out, out)
    # The password in an "Other" address, where a log has it by itself
    for address, password in (
            ("mailtos://dana:Pa$$w0rd!x@mail.example.org", "Pa$$w0rd!x"),
            ("mailtos://dana:S3cr+t/pw@mail.example.org", "S3cr+t/pw"),
            ("mailtos://dana:S3cr%2Bt%2Fpw@mail.example.org/x", "S3cr+t/pw"),
            ("mqtts://dana:ab#cd$ef!gh@mail.example.org:1/x", "ab#cd$ef!gh"),
            ("json://dana:tr0ub4d&3x@mail.example.org", "tr0ub4d&3x"),
            ("json://dana:a@b:c!d@mail.example.org", "a@b:c!d")):
        out = by({"type": "custom", "secret": address},
                 f"auth {password} rejected by server")
        check(f"the password of {address}, alone in a line",
              out == "auth <removed> rejected by server", out)
    out = by({"type": "custom", "secret":
              "ntfys://ntfy.example.org:8080/dana/@printer"},
             "sent 8080 bytes for the printer")
    check("...a port and a path aren't one",
          out == "sent 8080 bytes for the printer", out)
    # A setting that is part of an e-mail address elsewhere
    for literal, text in (
            ("dana.lane", "Author: Dana <dana.lane@lane-family.example>"),
            ("lane-family.example",
             "smtp: recipient sammy.lane@lane-family.example refused"),
            ("lane-family.example",
             "# ask sammy.lane@lane-family.example")):
        out = S.scrub_text(text, [literal])
        check(f"an address {literal} is part of goes whole",
              "lane" not in out and "<email>" in out, out)
        out = S.scrub_data({"a": [text]}, [literal])
        check("...as a value too", "lane" not in str(out), out)
    out = S.scrub_text("mqtt://dana:SeedMqPw77@broker.lane-family.example"
                       ":1/x failed", ["broker.lane-family.example"])
    check("...a login in an address is still taken out as one",
          "SeedMqPw77" not in out and "dana" not in out, out)
    # A country code, a space, the rest in one piece
    for number in ("+1 5550104567", "+44 7700900123", "+1 5550107788",
                   "+33 612345678", "+1-5550104567"):
        gone(f"a phone number written {number}", f"call {number} now",
             number, number.split()[-1][-7:])
    for text in ("offset +0.123456789 mm", "moved +12.5 345.25 0.2",
                 "Stats 1234.5: bytes_write=1205342 bytes_read=3391872",
                 "delta +1 of 250 layers at 1766620800"):
        kept(f"not a phone number: {text}", text)


def run_forms_tests():
    """The forms private data takes in configs and logs, a line each
    (tests/test_privacy.py puts more of them through the real gathering
    code)."""
    key, user = "azGDORePK8gMaC0QOYAMyEEuzJnyUi", "uQiRzpo4DXghDmr9QzzfQu27cmV"
    for name, text, *private in (
            ("curl's form, quoted", f'command: curl --form-string "token={key}"'
             f' --form-string "user={user}" https://api.pushover.net/1/m',
             key, user),
            ("curl's form, not quoted", f"command: curl -F token={key} -F "
             f"user={user} https://api.pushover.net/1/m", key, user),
            ("a login after -u", "running curl -u steve:plug77 http://a.lan/x",
             "plug77", "steve"),
            ("a login after -u, no known program", "x -u steve:plug77",
             "plug77"),
            ("mosquitto's -P", "command: mosquitto_pub -u a -P mqtt88 -m off",
             "mqtt88"),
            ("sshpass", "command: sshpass -p mqtt88 ssh pi@10.0.0.2",
             "mqtt88"),
            ("a bare word of a command", "command: /home/pi/x.sh mqtt88",
             "mqtt88"),
            ("a command below its name", "command:\n    a.sh -q mqtt88",
             "mqtt88"),
            ("--authkey", "tailscale up --authkey tskey" "-auth-kABC1-abc2DEF3",
             "kABC1", "abc2DEF3"),
            ("on the next line", "[mqtt]\npassword:\n    next99\nport: 1",
             "next99"),
            ("quoted in a log line", 'connect(host="a.lan", password="q 55")',
             "q 55", "a.lan"),
            ("name: value in a log line", "12:00 INFO mqtt password: q55",
             "q55"),
            ("a notifier of any service", "url: pbul://o.gn5kj6nfhv",
             "gn5kj6nfhv"),
            ("Twilio's phone number", "url: twilio://A:b@+15551234567/+1555765",
             "1234567", "1555765"),
            ("an address in an address",
             "/x?url=http%3A%2F%2Frobin%3Apass9%4010.0.0.9%2Fsnap", "pass9",
             "10.0.0.9"),
            ("an e-mail address in one", "to=steve%40example.net", "steve"),
            ("a Discord bot's token", "token rejected: MTk4NjIyNDgzNDcxOTI1Mj"
             "Q4.Cl2FMQ.ZnCjm1XVW7vRze4b7Cq4se7kKWs", "ZnCjm1", "MTk4"),
            ("a Gotify token", "Gotify token AbCdEf123456.78 refused",
             "AbCdEf"),
            ("a login in base64", "sent dXNlcjpsZXRtZWluOQ== there",
             "dXNlcjps"),
            ("a password in a camera's path",
             "http://10.0.0.9:88/admin/pass9/snap.jpg", "pass9"),
            ("JSON in a text", r'{"m": "{\"token\": \"abc12\"}"}', "abc12"),
            ("lines in a text", r'{"m": "IP:\n10.0.0.9\npassword: abc 12"}',
             "10.0.0.9", "abc", "12"),
            ("a private key", "-----BEGIN RSA PRIVATE KEY-----\nMIIabc\nxyz1"
             "\n-----END RSA PRIVATE KEY-----", "MIIabc", "xyz1"),
            ("a Wi-Fi name in quotes", "associate with SSID 'Example Family 5G'",
             "Example", "Family"),
            ("a Wi-Fi name with spaces", "wlan0: SSID=Example Family 5G freq=24",
             "Example", "Family"),
            ("...and wherever else it is", "SSID 'Example 5G'\nExample 5G is up",
             "Example"),
            ("a board's id", "can't open usb-Klipper_rp2040_E6617C93E3-if00",
             "E6617C93E3"),
            ("a board's id that isn't hex",
             "usb-FTDI_FT232R_USB_UART_A50285BI-if00", "A50285BI"),
            ("a serial number", "serial number: 01S00C123, SN 01S00C456",
             "01S00C"),
            ("a CAN board's id", "canbus_uuid: 1a2b3c4d5e6f", "1a2b3c"),
            ("a MAC address with no colons", "b827eb123456 b827.eb12.3456",
             "b827"),
            ("names on a home network", "a-mac.lan steve.local nas.fritz.box",
             "a-mac", "steve", "nas"),
            ("an address as a name", "ip-192-168-1-50", "168"),
            ("a stick's folder", "/media/steve/USB", "steve"),
            ("a phone: six groups", "+33 6 12 34 56 78", "34 56"),
            ("a phone: tel:", "tel:+15551234567", "1234567"),
            ("a phone: wa.me", "https://wa.me/15550104567", "5550104567"),
            ("a phone: a slash", "030/1234567", "1234567"),
            ("a country's ending, Polish", "steve.pl/abc", "steve"),
            ("a country's ending", "nas.steve.hu:8080/y nas.example.sg/snap?u=abc",
             "steve", "abc"),
            ("a phone: long dashes", "555\u2013010\u20134567", "4567"),
            ("a phone: a direction mark", "+1\u200f555-0104567", "0104567"),
            ("a phone: other digits", "\u0660\u0665\u0664\u0661\u0662"
             "\u0663\u0664\u0665\u0666\u0667", "\u0664\u0665"),
            ("a phone beside another number", "555-0104567 12 5", "0104567")):
        gone(name, text, *private)
    for name, text in (
            ("a firmware's version", '"firmware": "1.3.3.36", version 2.3.4.5'),
            ("rows of numbers", "0 1000 2000 300\n123 456 789"),
            ("a printer's error", "error 0300 0100 0001 0001"),
            ("a board with no id", "usb-1a86_USB_Serial-if00"),
            ("a stick", "/media/usb0/x.gcode"),
            ("units and objects", "5.mm/s heater.kp/ki printer.toolhead.ab/cd"
             " gcode_macro.py/12"),
            ("a command's program and options",
             "command: python3 /home/pi/scripts/led.py --on --quiet"),
            ("a word about curl", "curl failed, ssh is off"),
            ("a header's empty settings under it",
             "; printhost_password = \n; printhost_port = \n; x = 1"),
            ("Python's own", "threading.local() at self.lan")):
        kept(name, text)
    gone("...but not a private address after \"version\"",
         "version: 192.168.1.5", "192.168")
    # What a report is read for, once removed by mistake (review, 26 Dec)
    for name, text in (
            ("the text of a pause", '{"command": "M0 Insert magnets"}'),
            ("...in a configuration", "command: M0 Insert magnets"),
            ("a spool with no tag", '"tray_uuid": "' + "0" * 32 + '"'),
            ("a slicer's version of four numbers",
             "; generated by OrcaSlicer 2.3.1.10 on 2026-12-01"),
            ("...with a space in its name", "Snapmaker Orca 2.1.2.5"),
            ("Marlin's version", "FIRMWARE_NAME:Marlin 2.1.2.4 (Jan  1 2025)"),
            ("what is wrong with a token", "The token is invalid or was reset"),
            ("...with a password", "Email password is missing"),
            ("a maker's own user", 'user: pi, "user": "No User"'),
            ("Moonraker's own users", '"user": "_TRUSTED_USER_"'),
            ("a share of the processor's time", "cpu user=12.5 system=3.1"),
            ("a user in a sentence", "said by the user:\n  no address")):
        kept(name, text)
        value = S.scrub_data({"m": text})["m"]
        check("...as a value", value == text, value)
    out = S.scrub_data({"command": "M0 Insert magnets", "tray_uuid": "0" * 32})
    check("...a pause's text and an empty tag under their names",
          out == {"command": "M0 Insert magnets", "tray_uuid": "0" * 32}, out)
    gone("...but not the words of a program", "command: notify.sh hunter2",
         "hunter2")
    gone("...nor a real tag", '"tray_uuid": "AABBCCDDEEFF0011"', "AABBCC")
    gone("...nor a private address after a slicer's name",
         "OrcaSlicer 192.168.1.5", "192.168")
    # A Wi-Fi or a computer called by an ordinary word
    text = ("[homing_override]\nHome all, print started\nprint_stats\n"
            "[include mainsail.cfg]\nzed_offset zed")
    for name in ("print", "mainsail", "Home", "G28", "123"):
        found = S.literals_from({"hostname": name, "n": {"ssid": name}})
        check(f"a computer or Wi-Fi called {name}: no word of the files goes",
              S.scrub_text(text, found) == text, S.scrub_text(text, found))
    out = S.scrub_text(text, S.literals_from({"hostname": "zed"}))
    check("...a short name of its own: only where it stands by itself",
          "zed_offset <removed>" in out, out)
    check("...a name that isn't in plain letters, as JSON writes it",
          "u0441" not in S.scrub_text(json.dumps("x \u0441\u0430\u0448\u0430"),
                                      ["\u0441\u0430\u0448\u0430"]))
    lots = "x: 1\n" * 13106 + "password:\n    next99\n" + "x: 1\n" * 20000
    check("a value on the next line isn't parted from its name where a long "
          "file is cut", "next99" not in S.scrub_text(lots))
    groups = list(S.pieces(io.StringIO("a\nb:\n  c\n  d\ne\n"), 3))
    check("...nor where a log is read a piece at a time",
          ["b:\n", "  c\n", "  d\n"] == groups[0][-3:]
          and sum(groups, []) == ["a\n", "b:\n", "  c\n", "  d\n", "e\n"],
          groups)
    used = set()
    names = [S.scrub_name(f"order {x}@example.net.gcode", (), used)
             for x in ("steve", "dana")]
    check("the names of files: scrubbed, and never two the same",
          names == ["order (email).gcode", "order (email) (2).gcode"], names)


def run_python_prints_tests():
    """A secret as Python prints it: bytes, a tuple (26 Dec: the b went
    and the password stayed)."""
    for text in ("{'password': b'kestrel'}", '{"password": b"kestrel"}',
                 "'token': rb'kestrel'", "'access_code': u'kestrel'",
                 "'password': ('kestrel',)", "'topic': b'kestrel-9x'",
                 "sent {\"auth\": \"{'password': b'kestrel'}\"}"):
        gone("a value as Python prints bytes or a tuple: " + text, text,
             "kestrel")
    out = S.scrub_data({"topic": b"kestrel-9x", "webhook": bytearray(
        b"kestrel-9x"), "password": b"kestrel", "state": b"printing"})
    check("bytes under a private name in a structure are removed",
          "kestrel" not in json.dumps(out, default=str)
          and out["state"] == "printing", out)
    kept("a name's value that only starts like bytes stays readable",
         "state: busy")


def run_scrub_tests():
    # ---- removed: what it looks like, whatever it's called ----
    gone("IPv4 anywhere", "connected to 192.0.2.31:4665 from 10.0.0.7",
         "192.0.2.31", "10.0.0.7")
    gone("IPv6", "addr fe80::1c2b:3ff:fe4a:b2c1 up", "fe80::1c2b")
    gone("MAC", "ether 2c:cf:67:12:ab:9e", "2c:cf:67:12:ab:9e")
    gone("NFC tag id", 'last_uid: "04:A3:5B:22:7F:61:80"', "04:A3:5B")
    gone("e-mail, even unlabelled", "sent to steve.k+print@example.com ok",
         "steve.k+print@example.com")
    gone("phone: international", "call +1 555-010-4567 now", "555-010-4567")
    gone("phone: US", "(555) 123-4567", "123-4567")
    gone("phone: local with dashes", "014-1234567", "014-1234567")
    gone("phone: bare with a leading 0", "contact 0123456789", "0123456789")
    gone("card number (Luhn)", "card 4111 1111 1111 1111", "4111 1111")
    gone("IBAN", "DE89 3704 0044 0532 0130 00", "3704 0044")
    gone("IPv6 ending in an IPv4 address", "from ::ffff:192.168.1.57 ok",
         "168.1.57", "ffff")
    gone("Telegram token in Telegram's own API address",
         "POST https://api.telegram.org/bot123456789:AAHdqTcvCH1vGWJxfSeofSAs"
         "0K5PALDsaw/sendMessage", "AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw")
    gone("an ntfy.sh topic in a web address",
         "POST https://ntfy.sh/steve_printer HTTP/1.1", "steve_printer")
    kept("...not ntfy's documentation", "see https://ntfy.sh/docs/publish/")
    gone("a Pushover user key in a web address",
         "https://api.pushover.net/1/messages.json?token=azGDORePK8gMaC0QOYAM"
         "yEEuzJnyUi&user=uQiRzpo4DXghDmr9QzzfQu27cmVRsG",
         "uQiRzpo4DXghDmr9QzzfQu27cmVRsG", "azGDORePK8gMaC0QOYAMyEEuzJnyUi")
    kept("...not a short user= value", "GET /x?user=pi&page=2")
    gone("secrets in a dict as Python logs it",
         "config: {'token': 'abc123', 'name': 'x', 'password': \"hunter2\"}",
         "abc123", "hunter2")
    kept("...other values in it stay", "{'name': 'Voron', 'layers': 12}")
    gone("a Wi-Fi name by its label", 'ssid="ExampleFamily"\nESSID: Example5G\n',
         "ExampleFamily", "Example5G")
    gone("a Windows user name with a space",
         "; file = C:\\Users\\Steve Example\\Desktop\\Benchy.3mf",
         "Steve", "Example")
    gone("...and a Mac's", "/Users/Steve Example/Documents/x.gcode", "Example")
    kept("...not the words after a maker's user name",
         "copied /home/pi to the stick and /home/mks too")
    gone("password = in a config", "password = hunter2\n", "hunter2")
    gone("a commented-out password", "# password: hunter2\n", "hunter2")
    gone("a long base64 blob", "data = gASVygMAAAAAAAB9lCiMAXaUSwWMBGZ0b2iUjBtudW1weS5wb2x5bm9t+/aW",
         "gASVygMAAAAAAAB9")
    gone("Bearer, short", "Bearer tk_secret", "tk_secret")
    gone("key=value loose in a log line", "from 1.2.3.4 key=zzz9", "zzz9")
    gone("api_key: in YAML", "  moonraker_api_key: abcd1234\n", "abcd1234")
    gone("JSON secret", '{"auth_token": "s3cr3t-value"}', "s3cr3t-value")
    gone("Telegram chat id and Pushover user key",
         '{"chat_id": "-1001234567890", "user_key": "uQiRzpo4DXghDmr9Q"}',
         "1001234567890", "uQiRzpo4DXghDmr9Q")
    gone("ntfy topic in JSON", '{"topic": "steve-shop-3x9"}',
         "steve-shop-3x9")
    gone("secret in a URL query", "GET /hook?key=AbC123xyz&x=1", "AbC123xyz")
    gone("credentials in a URL", "rtsp://admin:pa55@cam.local/stream",
         "admin:pa55")
    # The debug recording's lines are read as what they are (values, not
    # one long text): the same things go, the line stays JSON, numbers
    # stay numbers
    import json as _json
    state = {"webhooks": {"state": "ready"}, "print_stats": {
        "filename": "benchy.gcode", "print_duration": 1797894061.603},
        "configfile": {"settings": {"mcu": {"serial":
            "/dev/serial/by-id/usb-Klipper_stm32_3A0041000B504B4633373520"}},
            "note": "ask steve@example.org, server 192.168.7.31"},
        "ntfy": {"token": "tk_AbCdEf0123456789xyzQ", "topic": "u1-martha",
                 "api_key": 123456789},
        "host": "http://user:pw@printer.lan:7125/x", "pad": [0.5] * 200}
    rec = ("2026-12-21 23:00:04,602 DEBUG [Hi] pushraker.recording: REC "
           "[creality-hi] " + _json.dumps([1797886804.574, "status_all",
                                           state]))
    out = S.scrub_text("first line 192.168.7.30\n" + rec + "\nlast")
    line = out.split("\n")[1]
    back = _json.loads(line[line.index("] [") + 2:])
    check("a recording line: everything private gone",
          not any(p in out for p in (
              "192.168.7.3", "steve@", "3A0041000B504B4633373520",
              "tk_AbCdEf", "u1-martha", "123456789", "user:pw")),
          line[:400])
    check("...still JSON, its numbers and plain values as they were",
          back[0] == 1797886804.574 and back[1] == "status_all"
          and back[2]["print_stats"]["print_duration"] == 1797894061.603
          and back[2]["print_stats"]["filename"] == "benchy.gcode"
          and back[2]["webhooks"] == {"state": "ready"}
          and back[2]["pad"] == [0.5] * 200, line[:300])
    check("...the lines around it scrubbed as ever",
          out.startswith("first line <ip>\n") and out.endswith("\nlast"),
          out[:40])
    cut = rec[:rec.index('"pad"') + 30]
    done = S.scrub_text(cut)
    check("...a recording line cut short: scrubbed as plain text",
          not any(p in done for p in ("192.168.7.3", "steve@", "tk_AbCdEf",
                                      "u1-martha", "user:pw")), done[-300:])
    gone("the topic in Apprise's own line, on one's own ntfy server",
         "apprise: Sent ntfy notification to "
         "'https://ntfy.myhome.example/u1-martha'.", "u1-martha")
    gone("a Discord webhook with its API version",
         "https://discord.com/api/v10/webhooks/123456789012345678/"
         "AbC-dEf_GhIjKlMnOpQrStUvWxYz0123456789", "AbC-dEf_GhIjK")
    gone("...the other private words too, and their plurals",
         '{"mqttUsername": "steveUser77", "userTokens": "zzPluralTok88", '
         '"accessCode": "12ab34cd"}', "steveUser77", "zzPluralTok88",
         "12ab34cd")
    gone("...a camelCase name with no other private word near it",
         '{"userToken": "zzAloneSecret55", "wifiPassword": "hunter2wifi"}',
         "zzAloneSecret55", "hunter2wifi")
    rec2 = ("2026-12-21 23:00:04,602 DEBUG [Hi] pushraker.recording: REC "
            "[hi] " + _json.dumps([1.5, "status", {
                "net": {"mac": "00:1e:06:33:12:45", "ip6": "2001:0e00::1",
                        "Authorization": "Basic dXNlcjpwYXNz"},
                "192.168.1.5": 1, "192.168.1.6": 2,
                "pad": [0.25] * 300}]))
    out2 = S.scrub_text(rec2)
    check("a recording line: an address made only of digits and e, a "
          "login under Authorization",
          not any(p in out2 for p in ("00:1e:06", "2001:0e00",
                                      "dXNlcjpwYXNz", "192.168.1.")), out2[:300])
    check("...two names scrubbed to the same text: both values kept",
          len(_json.loads(out2[out2.index("] [") + 2:])[2]) == 4, out2[:300])
    gone("names in camelCase", '{"accessToken": "zzTopSecretValue99", '
         '"clientSecret": "qqAnotherSecret77"}', "zzTopSecretValue99",
         "qqAnotherSecret77")
    gone("...a password holding @ or /", "rtsp://admin:P@5s/w0rd@cam/live",
         "5s", "w0rd")
    gone("Authorization header", "Authorization: Bearer abc.def.ghi1234567",
         "abc.def.ghi1234567")
    gone("Telegram bot token",
         "123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw", "AAHdqTcvCH1v")
    gone("Discord webhook",
         "https://discord.com/api/webhooks/1234567890/abcDEF_ghi-jkl",
         "1234567890/abcDEF")
    gone("JWT (Home Assistant token)",
         "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.sflKxwRJSMeKKF2QT4fwpM",
         "eyJhbGciOiJIUzI1NiJ9")
    gone("a long random string (an API key), unlabelled",
         "key in log: 9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b",
         "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b")
    gone("a Moonraker API key (32 hex)", "x-key d41d8cd98f00b204e9800998ecf8427e",
         "d41d8cd98f00b204e9800998ecf8427e")
    gone("UUID", "instance 95c4ddde-30bc-45f8-9fd0-7e05c0252f7b", "95c4ddde")
    gone("MCU id in a serial path",
         "serial: /dev/serial/by-id/usb-Klipper_rp2040_5044466778B83A1C-if00",
         "5044466778B83A1C")
    gone("notification address", "ntfys://ntfy.home-1234.example/u1-martha",
         "home-1234", "u1-martha")
    gone("a self-hosted server's name in a URL",
         "Spoolman at http://spoolman.steve-home.net:7912/api",
         "steve-home")
    gone("a user name in a home folder", "/home/stevek/printer_data/logs",
         "stevek")
    out = S.scrub_text("ssid MyHomeWiFi and host steves-u1",
                       ["MyHomeWiFi", "steves-u1"])
    check("exact strings given (Wi-Fi name, host name)",
          "MyHomeWiFi" not in out and "steves-u1" not in out, out)
    check("Wi-Fi and host names found in the printer's answers",
          S.literals_from({"network": {"wlan0": {"ssid": "MyHomeWiFi"}},
                           "system_info": {"hostname": "steves-u1"}})
          == ["MyHomeWiFi", "steves-u1"]
          and S.literals_from({"hostname": "mks"}) == [])

    # ---- kept: what a port needs ----
    kept("log time stamps and dates",
         "2026-12-15 17:13:53,534 INFO root: started 15/12/2026 at 17:13")
    kept("decimals and Unix times", "eventtime 1797289940.073 temp 25.88")
    kept("a bed mesh (a grid of numbers)",
         "0.0125, -0.0375, 0.05\n0 0 0 0 0 0 0 0 0 0\n1 2 3 4 5 6 7 8 9")
    kept("G-code", "G1 X120.5 Y87.25 E0.04512 F3000\nM104 S210\nM600")
    kept("versions and git hashes",
         "Klipper v0.13.0-120-g5038f90e "
         "5038f90eb5c5d082da5d115ea116791cb4f8f650")
    kept("object names and config keys that only sound like secrets",
         "bypass_autoload = 1\nvariable_user_park_move_macro = '_MMU_PARK'\n"
         "[filament_switch_sensor mmu_shared_exit]\nkeyboard: none")
    kept("a 3MF object name", '{"name": "7RW_COASTER-711521D5517AF091_ID_0_COPY_0"}')
    kept("macro and file names", "SET_PAUSE_NEXT_LAYER ENABLE=1 "
         "_MMU_PARK_MOVE Benchy_PLA_0.2mm_1h03m.gcode")
    kept("public sites", "https://github.com/moggieuk/Happy-Hare "
         "https://ntfy.sh/ https://pypi.org/project/pushraker/")
    kept("Klipper's clock line", "time_avg=2582.040(843.493) "
         "clock_avg=217264091037.890(70855471552.594)")
    kept("columns of numbers", "Swap:        4194300           0     4194300")
    kept("an nginx upstream name", "proxy_pass http://apiserver/websocket;")
    gone("a single-label host with no port", "http://steves-voron/ and "
         "ws://steves-voron/websocket", "steves-voron")
    kept("an upstream named in the same file",
         "upstream myprinter {\n  server 127.0.0.1:7125;\n}\n"
         "proxy_pass http://myprinter/;")
    gone("a single-label host with a port", "http://steves-pi:7125/x",
         "steves-pi")
    kept("Bambu firmware versions", '"sw_ver": "00.00.06.40", "01.02.00.00"')
    gone("a module's serial number", '{"name": "ams/0", "sn": "19C06A4B1200214"}',
         "19C06A4B1200214")
    gone("an address with a 0 in it", "10.0.0.5 and 192.0.2.31",
         "10.0.0.5", "192.0.2.31")
    kept("loopback", "http://127.0.0.1:7125/printer/info")
    kept("generic printer user folders", "/home/pi/x /home/lava/y /home/mks/z")
    kept("a long id that isn't a card (fails the network prefix)",
         "thread 131205834725456 started")
    kept("words after Basic aren't a credential", "BASIC VARIABLES")
    kept("key = value across lines isn't joined",
         "serial_number:\n  hardware_desc: QIDI")
    # Progress, as it goes (the page's Anonymizing bar)
    seen = []
    big = "line from 192.0.2.5 at 12:00\n" * 20000
    out = S.scrub_text(big, (), seen.append)
    check("progress: rising, ending at the whole length",
          seen and seen == sorted(seen) and seen[-1] == len(big)
          and len(seen) > 2 and "192.168" not in out, seen[-3:])
    # The Klipper diagnostics' package: anonymizing reports up to 99 as it
    # goes (100 comes from collect when the file is made)
    import importlib.util
    import tempfile
    spec = importlib.util.spec_from_file_location(
        "mr_diag", os.path.join(HERE, "..", "harnesses", "moonraker",
                                "diagnostics.py"))
    diag = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(diag)
    with tempfile.TemporaryDirectory() as d:
        log = os.path.join(d, "klippy.log")
        with open(log, "w") as f:
            f.write("Sent to 10.0.0.7\n" * 30000)
        said = []
        diag._zip({"/server/info": {"x": 1}}, [("klippy.log", log)], [], None,
                  "api", {}, [], "now", "test", "P", said.append)
    check("Klipper diagnostics: anonymizing progress rises to 99",
          said and said == sorted(said) and said[-1] == 99, said[-3:])

    # Logs: the last 3 days only, by the dates on their lines
    import datetime as dt
    now = dt.datetime(2026, 12, 15, 12, 0).timestamp()
    iso = ("2026-12-10 08:00:00,1 old\n  traceback line\n"
           "2026-12-13 09:00:00,1 new\n  its traceback\n")
    check("logs: lines older than 3 days cut, undated lines kept with "
          "theirs", diag.recent(iso, now) ==
          "2026-12-13 09:00:00,1 new\n  its traceback\n",
          diag.recent(iso, now))
    crows = "[12/01/26 10:00:00] crowsnest: old\n[12/14/26 10:00:00] new\n"
    check("logs: Crowsnest's dates (12/14/26)",
          diag.recent(crows, now) == "[12/14/26 10:00:00] new\n")
    sysl = "Dec  1 10:00:00 host old\nDec 14 10:00:00 host new\n"
    check("logs: syslog's dates (no year)",
          diag.recent(sysl, now) == "Dec 14 10:00:00 host new\n")
    klippy = ("Start printer at Tue Dec  1 10:00:00 2026 (1)\nStats 1\n"
              "Start printer at Sun Dec 13 10:00:00 2026 (2)\nStats 2\n")
    check("logs: Klipper's (dated only where it starts)",
          diag.recent(klippy, now).startswith("Start printer at Sun Dec 13"))
    longrun = "Start printer at Tue Dec  1 10:00:00 2026 (1)\nStats 9\n"
    check("logs: one long Klipper run: from its start",
          diag.recent(longrun, now) == longrun)
    check("logs: no dates at all: the whole text",
          diag.recent("a\nb\n", now) == "a\nb\n")
    check("logs: Unix times", diag.recent(
        "[1797000000.1, x]\n[%d.5, y]\n" % (now - 3600), now)
        .startswith("[%d.5" % (now - 3600)))
    # Streaming (21 Dec): where a log's last days start, found a line at a
    # time in the file, the same place recent() cuts
    with tempfile.TemporaryDirectory() as d:
        for label, text in (("iso", iso), ("crows", crows), ("syslog", sysl),
                            ("klippy", klippy), ("longrun", longrun),
                            ("undated", "a\nb\n"),
                            ("unix", "[1797000000.1, x]\n[%d.5, y]\n"
                             % (now - 3600))):
            fp = os.path.join(d, label)
            with open(fp, "w", encoding="utf-8") as f:
                f.write(text)
            with open(fp, "rb") as f:
                got = f.read()[diag._recent_from(fp, 0, now):].decode()
            check(f"logs streamed: {label} cut where recent() cuts",
                  got == diag.recent(text, now), (got, diag.recent(text, now)))
        # A whole diagnostics zip on disk: a log's recent part, scrubbed,
        # a .gz one unpacked first, nothing returned but the path
        import zipfile as zf
        import gzip
        lp = os.path.join(d, "log0")
        with open(lp, "w") as f:
            f.write(iso + "2026-12-14 10:00:00,1 to 10.0.0.7\n")
        gzp = os.path.join(d, "log1")
        with gzip.open(gzp, "wb") as f:
            f.write(iso.encode())
        out = os.path.join(d, "out.zip")
        r = diag._zip({"/server/info": {"x": 1}},
                      [("klippy.log", lp), ("old.log.1.gz", gzp)], [], None,
                      "api", {}, [], "now", "test", "P", None, out, d)
        with zf.ZipFile(out) as z:
            k = z.read("logs/klippy.log").decode()
            g = z.read("logs/old.log.1").decode()
            lvl = z.getinfo("logs/klippy.log").compress_type
        # (dated days ago, against today's clock: from its last dated line)
        check("diagnostics on disk: the path back, the log's recent part, "
              "scrubbed", r == out and k.startswith("2026-12-14 10:00:00")
              and "10.0.0.7" not in k, k)
        check("...a .gz log unpacked to disk and cut the same way",
              g == diag.recent(iso, now) or g.startswith("2026-12-13"), g)
        check("...and its unpacked copy removed",
              not os.path.exists(gzp + ".txt"))
    # A compressed log never unpacks whole into memory: its last part
    import gzip
    with tempfile.TemporaryDirectory() as d:
        gz = os.path.join(d, "log0")
        with gzip.open(gz, "wb") as f:
            f.write(b"old line\n" * 300000 + b"the newest line\n")
        text = diag._read(gz, "nginx.log.1.gz", 64 * 1024)
        check("a compressed log: unpacked, only its last part kept",
              len(text) == 64 * 1024 and text.endswith("the newest line\n"),
              len(text))
        check("...a small one whole",
              diag._read(gz, "x.gz") == "old line\n" * 300000
              + "the newest line\n")
        plain = os.path.join(d, "log1")
        with open(plain, "w") as f:
            f.write("plain\n")
        check("...a plain one as it is", diag._read(plain, "x.log") == "plain\n")
    # Never megabytes in one search: one search can't be interrupted, and
    # on a printer Moonraker waits for it (Rule one)
    class Spy:
        """A pattern that notes the longest stretch it was run on."""
        def __init__(self, pattern):
            self.pattern, self.longest = pattern, 0

        def finditer(self, text, pos=0, endpos=None):
            end = len(text) if endpos is None else endpos
            self.longest = max(self.longest, end - pos)
            return self.pattern.finditer(text, pos, end)
    big = "Start printer at Tue Dec  1 10:00:00 2026 (1)\n" + \
        "Stats 1.5: gcodein=0 mcu: mcu_awake=0.002 freq=71999920\n" * 40000
    spy = diag._LOG_TIME = Spy(diag._LOG_TIME)
    try:
        out = diag.recent(big, now)
    finally:
        diag._LOG_TIME = spy.pattern
    check("logs: megabytes of undated lines searched a piece at a time",
          out == big and 0 < spy.longest <= 2 * diag._STEP, spy.longest)
    old_then_new = big + "2026-12-13 09:00:00,1 new\nmore\n"
    check("...and still cut at the first recent line",
          diag.recent(old_then_new, now) == "2026-12-13 09:00:00,1 new\nmore\n")
    import json
    import re
    oneline = json.dumps({f"k{i}": {"name": f"part{i}", "token": f"tok{i}x",
                                    "at": "http://voron.lan/x"}
                          for i in range(20000)})
    parts = S._parts(oneline)
    check("a file that is one long line is scrubbed a piece at a time",
          "".join(parts) == oneline
          and max(len(p) for p in parts) <= 2 * S._PART,
          max(len(p) for p in parts))
    out = S.scrub_text(oneline)
    check("...with every secret in it still removed",
          not re.search(r"tok\d+x", out) and "voron.lan" not in out and '"part19999"' in out,
          out[-200:])
    nobreaks = "x" * (5 * S._PART)
    check("...even with nowhere to cut",
          "".join(S._parts(nobreaks)) == nobreaks
          and max(len(p) for p in S._parts(nobreaks)) <= 2 * S._PART)
    line = ("POST /api/webhooks/123456789012345678/abcDEF_ghi-jklMNOpqrSTU"
            "vwxYZ0123456789 HTTP/1.1")
    out = S.scrub_text(line)
    check("a Discord webhook as a log's request line (no host)",
          "abcDEF" not in out and "123456789012345678" not in out
          and out.endswith("HTTP/1.1"), out)
    run_settings_scrub_tests()
    run_names_tests()
    run_forms_tests()
    run_python_prints_tests()
    import time
    began = time.monotonic()
    line = "x http://10.0.0.1/ " + "a." * 20000
    S.scrub_text(line)
    took = time.monotonic() - began
    check("one long line of dotted text: no address looked for at each dot",
          took < 3, took)
    ids = (S.MatrixServer(":synapse"),)
    for shape in ("@" * 3, "$a", "!a:", "@a=", "#a", "%40", "@a:synapse",
                  "@" + "a" * 250 + " ", ":synapse", "\n#a:b.cd"):
        began = time.monotonic()
        S.scrub_text(shape * (600000 // len(shape)), ids)
        took = time.monotonic() - began
        check(f"600 KB of {shape[:12]!r}, as a Matrix name could start: "
              "no longer than any text", took < 6, took)
    out = S.scrub_text("sending Gotify notification to push.example-lan.net.",
                       ("Push.Example-Lan.net",))
    check("a server's name typed with capitals, in small letters in a log",
          "example-lan" not in out, out)
    out = S.scrub_text("sending Telegram:9823531147 notification.")
    check("a chat's number in Apprise's own line", "98235" not in out, out)
    got = S.literals_from({"gcode_macro wifi": {
        "variable_wifi_password": "'Quoted-Secret-77'"}})
    check("a macro's password without the quotes it is written in",
          "Quoted-Secret-77" in got, got)
    got = S.settings_literals({"destinations": [
        {"type": "sms", "service_extra": "x=False,secret77; y=false word12"}]})
    check("an SMS provider's field that has \"false\" and more: only the more",
          {"secret77", "word12"} <= set(got)
          and "false" not in {x.lower() for x in got}, got)
    out = S.scrub_text("email_check_certificate: false\nemail_port: 465\n"
                       "email_security: ssl\nemail_from: me@x.example\n")
    check("how email is sent stays in, who sends it doesn't",
          "certificate: false" in out and "465" in out
          and "security: ssl" in out and "me@x" not in out, out)
    own = S._OWN_VERSION
    out = S.scrub_text('{"pushraker": "%s+arch1", "host": "192.0.2.9"}'
                       % own)
    check("Pushraker's own version isn't taken for an address",
          own in out and "192.0.2.9" not in out, out)
    return _failures


if __name__ == "__main__":
    run_scrub_tests()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
