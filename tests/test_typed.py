#!/usr/bin/env python3
"""What people type or paste into a destination: what a service allows is
taken and arrives as it was typed; what can't work is refused at its field,
and nothing goes anywhere but to the address that was entered."""
import base64
import json
import os
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
          "all_proxy", "ALL_PROXY"):
    os.environ.pop(k, None)

import apprise                                              # noqa: E402
import requests                                             # noqa: E402

from pushraker import (addresses, applite, mqtt, services,           # noqa: E402
                       servicesend, webhook, webhooksend)
from pushraker import discord as discordmod                 # noqa: E402
from pushraker import ntfy, settings as st                  # noqa: E402,F401

FAILS = []
COUNT = [0]


def check(what, ok, got=None):
    COUNT[0] += 1
    print(("  ok    " if ok else "  FAIL  ") + what
          + ("" if ok else f": {got!r}"))
    if not ok:
        FAILS.append(what)


NEW = {"auth": "none"}


def saved(dtype, channel=None, name="Phone", current=None, **fields):
    """(settings, the destination) after a save of one destination."""
    s = current or st.defaults("U1")
    item = dict({"id": "d1", "type": dtype, "name": name}, **fields)
    data = {"destinations": [item], "enabled": True}
    if channel is not None:
        data["dest_channels"] = {"d1": channel}
    s = st.validate(data, s)
    return s, s["destinations"][0]


def problems(d):
    return {p["field"]: p["message"] for p in d.get("problems") or []}


def test_addresses():
    print("Addresses")
    for typed, want in (
            ("http://home_assistant:8123", "http://home_assistant:8123"),
            ("Http://192.168.1.5/", "http://192.168.1.5"),
            ("http://[fd00::1]:80", "http://[fd00::1]:80"),
            ("http://münchen.example", "http://xn--mnchen-3ya.example"),
            # (another domain than strasse.example, which an older rule made
            # of it)
            ("http://straße.example", "http://xn--strae-oqa.example"),
            ("http://_x.example", ""),
            # (Persian, with the joiner that belongs to it)
            ("https://نامه\u200cای.example",
             "https://xn--mgba3gch31f060k.example"),
            ("https://кат.рф/a", "https://xn--80atz.xn--p1ai/a"),
            ("http://例え.テスト", "http://xn--r8jz45g.xn--zckzah"),
            ("http://مثال.إختبار", "http://xn--mgbh0fb.xn--kgbechtv"),
            ("\u200ehttps://a.example/x%20y/ ", "https://a.example/x%20y"),
            ("http://192.168..5", ""), ("http://192.168.1.300:80", ""),
            ("http://192.168.1", ""), ("http://ntfy-", ""),
            ("http://a..example", ""), ("http://a:0", ""),
            ("http://a:65536", ""), ("http://a:", ""),
            ("http://me:pw@a.example", ""), ("a.example", ""),
            ("http://a.example?x=1", ""), ("", "")):
        check(f"server {typed!r}", addresses.server(typed) == want,
              addresses.server(typed))
    for typed, want in (
            ("http://cam.lan?action=stream", "http://cam.lan/?action=stream"),
            ("http://spoolman_app:8000/", "http://spoolman_app:8000/"),
            ("Http://spool.lan", "http://spool.lan"),
            ("http://a.example/Ü?x=1#y", "http://a.example/Ü?x=1#y"),
            ("http://admin:pw@cam.lan/", ""), ("spool.lan:7912", "")):
        check(f"link {typed!r}", addresses.link(typed) == want,
              addresses.link(typed))
    for typed, want in (
            ("Dave <c@d.example>", "c@d.example"),
            ("mailto:c@d.example", "c@d.example"),
            ("a@пример.рф", "a@xn--e1afmkfd.xn--p1ai"),
            ("jürgen@d.example", ""), ("o'brien@d.example", ""), ("c@d..example", ""),
            (".c@d.example", ""), ("c.@d.example", ""), ("c@-d.example", ""),
            ("a+b@d.example", "a+b@d.example"), ("+ab@d.example", ""),
            ("a++b@d.example", ""), ("j@straße.example",
                                     "j@xn--strae-oqa.example"),
            ("root@localhost", ""), ("c@10.0.0.1", ""), ("c", "")):
        check(f"email {typed!r}", addresses.email(typed) == want,
              addresses.email(typed))


def stand_in(answer=None):
    """Every request that would leave: (method, address, its arguments)."""
    asked = []

    def request(method, where, **kw):
        asked.append((method, where, kw))
        r = requests.Response()
        r.status_code, r._content = answer or (200, b"{}")
        return r
    return asked, request


def sent(url, answer=None):
    asked, request = stand_in(answer)
    was = requests.request, requests.post
    requests.request = request
    requests.post = lambda where, *a, **kw: request(
        "POST", where, **dict(kw, data=a[0] if a else kw.get("data")))
    try:
        ap = apprise.Apprise()
        ok = ap.add(url) and ap.notify(title="T", body="b")
    finally:
        requests.request, requests.post = was
    return asked, bool(ok)


def test_other_server():
    print("Nothing goes to a server that wasn't entered")
    for server in ("http://192.168..5", "http://192.168.1.300:8080",
                   "http://192.168.1", "http://ntfy-",
                   "http://ntfy..example.com"):
        for auth in ("none", "token"):
            s, d = saved("ntfy", "workshop_printer_1", server=server,
                         auth=auth, secret="tk_" + "a" * 29)
            check(f"{server}, {auth}: refused, at its field",
                  list(problems(d)) == ["server"], problems(d))
            # (stored by an earlier version, or typed into the file)
            v = dict(st.view(s, d), server=server, auth=auth,
                     secret="tk_" + "a" * 29)
            for own in (True, False):
                asked, _ = sent(st.row_url(v, "complete", "high",
                                           st.Env(ntfy_token=own)))
                check("...and never sent to ntfy.sh", not [
                    a for a in asked if "ntfy.sh" in a[1]], asked)
    s, d = saved("ntfy", "workshop_printer_1",
                 server="http://192.168.1.30:8080", auth="none")
    asked, ok = sent(st.row_url(st.view(s, d), "complete", "high", st.Env()))
    check("a right one: to that server", ok and len(asked) == 1
          and asked[0][1].startswith("http://192.168.1.30:8080"), asked)
    for server in ("http://my_ntfy:8080", "http://[fd00::1]:8080",
                   "http://münchen.example"):
        s, d = saved("ntfy", "workshop_printer_1", server=server, auth="none")
        asked, ok = sent(st.row_url(st.view(s, d), "complete", "high",
                                    st.Env()))
        check(f"{server}: there", ok and len(asked) == 1
              and asked[0][1].startswith(d["server"]), (d, asked))
        s, d = saved("gotify", gotify_server=server, secret="A" * 15)
        if "[" in server:
            # (an older Apprise would send it to http://[fd00::]:8080)
            check("...Gotify: not taken", "gotify_server" in problems(d))
            continue
        asked, ok = sent(st.row_url(st.view(s, d), "complete", "high",
                                    st.Env()))
        check("...Gotify too", ok and len(asked) == 1
              and asked[0][1].startswith(d["gotify_server"] + "/message"),
              (problems(d), asked))
    for dtype, field in (("ntfy", "server"), ("gotify", "gotify_server"),
                         ("matrix", "service_server")):
        try:
            saved(dtype, **{field: "http://me:pw@a.example"})
            check(f"{dtype}: a login in the address: refused", False)
        except st.ConfigError as e:
            check(f"{dtype}: a login in the address: refused, at its field",
                  e.field == field and "user name" in str(e), str(e))


def test_fields():
    print("What was pasted, in the form the service wants")
    tok = "1234567890:" + "a" * 35
    for typed, want in (
            ("https://t.me/somechannel", "@somechannel"),
            ("somechannel", "@somechannel"), ("@abcd", "@abcd"),
            ("https://t.me/c/1234567/5", "-1001234567"),
            ("\u2212100123456", "-100123456"), ("١٢٣٤٥٦", "123456")):
        s, d = saved("telegram", typed, secret=tok)
        check(f"Telegram {typed!r}", s["dest_channels"]["d1"] == want
              and not d.get("problem"), (s["dest_channels"], problems(d)))
    s, d = saved("telegram", "https://t.me/+AbCdEf", secret=tok)
    check("...an invitation's link isn't a chat ID",
          "telegram_chat" in problems(d), problems(d))
    hook = "https://discord.com/api/webhooks/123456789012345678/" + "a" * 68
    for typed, want in ((hook + "?wait=true", hook),
                        (hook + "?wait=true&thread_id=4567890",
                         hook + "?thread_id=4567890")):
        s, d = saved("discord", secret=typed)
        check(f"Discord {typed[-30:]}", d["secret"] == want
              and not d.get("problem"), (d["secret"], problems(d)))
    asked, ok = sent(st.row_url(st.view(s, d), "complete", "high", st.Env()))
    check("...a thread: Discord is told", ok and
          "thread_id=4567890" in asked[0][1], asked)
    asked, ok = sent(st.row_url(st.view(s, d), "complete", "high", st.Env()),
                     (400, b'{"code": 220001, "message": "x"}'))
    check("...a forum channel without one: not sent", not ok)
    for typed, want in (("<@123456>", "123456"), ("<@&123456>", "role:123456"),
                        ("@Everyone", "everyone")):
        s, d = saved("discord", secret=hook, discord_mention=typed)
        check(f"Discord mention {typed}", d["discord_mention"] == want
              and not d.get("problem"), d["discord_mention"])
    s, d = saved("pushover", pushover_user="u" * 30, secret="a" * 30,
                 pushover_device="iphone, nexus5")
    asked, ok = sent(st.row_url(st.view(s, d), "complete", "high", st.Env()))
    got = [x[2].get("data") or {} for x in asked]
    check("Pushover: several devices", ok and not d.get("problem") and
          ",".join(str(g.get("device")) for g in got) == "iphone,nexus5",
          (problems(d), got))
    room = "https://matrix.to/#/%23caf%C3%A9%2Fbar%3Aexample.com?via=x"
    for kind, typed, want in (
            ("slack", "U0123456789", "U0123456789"),
            ("slack", "https://app.slack.com/client/T0123/C0123456789",
             "C0123456789"),
            ("slack", "https://team.slack.com/archives/C0123456789",
             "C0123456789"),
            ("matrix", "#a room:example.com", "#a room:example.com"),
            ("matrix", "#a/b?:example.com", "#a/b?:example.com"),
            ("matrix", "matrix:r/printer:example.com",
             "#printer:example.com"), ("matrix", room, room),
            ("signal", "+1 (555) 123-4567; +15557654321",
             "+15551234567, +15557654321"),
            ("signal", "11111111-2222-3333-4444-AAAAAAAAAAAA",
             "11111111-2222-3333-4444-aaaaaaaaaaaa"),
            ("homeassistant", "notify.ALL_DEVICES", "notify.all_devices"),
            ("mqtt", "/home/printer/", "/home/printer/"),
            ("mqtt", "дом/принтер", "дом/принтер"),
            # (Persian, with the joiner it is written with)
            ("mqtt", "/a/خانه\u200cها/", "/a/خانه\u200cها/")):
        got = st.tidy_field(kind, "service_channel", typed)
        check(f"{kind} {typed}", got == want
              and services.channel_ok(kind, got), got)
    for kind, typed in (("matrix", "#printer"), ("signal", "döner.01"),
                        ("mqtt", "$SYS/a"), ("mqtt", "a/+/b"),
                        ("slack", "#general")):
        check(f"...refused: {kind} {typed}", not services.channel_ok(
            kind, st.tidy_field(kind, "service_channel", typed)))
    check("Matrix: a link's room is read whole", services.matrix_room(room)
          == ("#café/bar:example.com", ""), services.matrix_room(room))
    check("...and a message in an old room", services.matrix_room(
        "https://matrix.to/#/!r:a.example/$abc/def:a.example?via=x")
        == ("!r:a.example", "$abc/def:a.example"))
    s, d = saved("bark", secret="https://api.day.app/AbCdEf123/")
    check("Bark: the key out of the app's address",
          d["secret"] == "AbCdEf123" and not d.get("problem"), problems(d))
    s, d = saved("bark", secret="https://bark.example/AbCdEf123/")
    check("...not out of one's own server's: it would go to the public one",
          "secret" in problems(d), problems(d))


def test_links_of_services():
    print("Microsoft Teams and Google Chat: the link as the service gives it")
    for link in (
            "https://prod-1.westeurope.logic.azure.com:443/workflows/"
            + "a" * 32 + "/triggers/manual/paths/invoke?api-version="
            "2016-06-01&sp=%2Ftriggers%2Fmanual%2Frun&sv=1.0&sig=" + "S" * 43,
            "https://chat.googleapis.com/v1/spaces/AAAA/messages?key=kkk"
            "&token=ttt"):
        if "azure" in link and not applite.has("workflows"):
            continue            # (Apprise 1.2.0, the Creality Hi's)
        s, d = saved("apprise", secret=link)
        check(f"{link[:40]}: taken", not d.get("problem")
              and "://" in d["secret"] and not d["secret"].startswith("http"),
              (d["secret"], problems(d)))
        if d.get("problem"):
            continue
        asked, ok = sent(st.row_url(st.view(s, d), "complete", "high",
                                    st.Env()))
        a, b = urllib.parse.urlsplit(link), urllib.parse.urlsplit(
            asked[0][1] if asked else "")
        q = dict(urllib.parse.parse_qsl(b.query),
                 **(asked[0][2].get("params") or {})) if asked else {}
        check("...and arrives there", ok and a.hostname == b.hostname
              and a.path == b.path and all(
                  q.get(k) == v for k, v in urllib.parse.parse_qsl(a.query)
                  if k in ("key", "token", "sig")), asked)
    s, d = saved("apprise", secret="https://example.com/x")
    check("any other link: refused as before", "secret" in problems(d))


GOT = []


class Hook(BaseHTTPRequestHandler):
    def do_POST(self):                                      # noqa: N802
        n = int(self.headers.get("Content-Length") or 0)
        GOT.append((self.path, self.headers.get("Authorization"),
                    json.loads(self.rfile.read(n))))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *a):
        pass


def test_webhook():
    print("A webhook's address, untouched")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Hook)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    at = f"127.0.0.1:{srv.server_address[1]}"
    for path in ("/x", "/x/", "/a//b", "/a%2Fb", "/x?a=1&a=2", "/x?x=1;y=2",
                 "/x?token=a+b", "/x?token=a%2Bb", "/x?a", "/x?A=b&c=",
                 "/x?a=%25", "/x?t=%D0%BA", "/api/webhook/-aB_c"):
        for name in ("Voron #2", "50%20off", "100%25", "%AB", "Café «1»"):
            del GOT[:]
            s, d = saved("webhook", webhook_url=f"http://{at}{path}")
            s["name"] = name
            ap = apprise.Apprise()
            ok = ap.add(st.webhook_url(st.view(s, d), "complete", st.Env())
                        ) and ap.notify(title="T", body="b")
            right = ok and len(GOT) == 1 and GOT[0][0] == path and \
                GOT[0][2]["printer"] == name and \
                GOT[0][2]["event"] == "complete"
            if not right or name == "Voron #2":
                check(f"{path}, a printer called {name}", right, GOT)
    for login, word in (("me:pw", "me:pw"), ("me", "me:"),
                        ("%D0%BA:p%40%2F", "к:p@/")):
        del GOT[:]
        s, d = saved("webhook", webhook_url=f"http://{login}@{at}/x")
        ap = apprise.Apprise()
        ap.add(st.webhook_url(st.view(s, d), "complete", st.Env()))
        ap.notify(title="T", body="b")
        check(f"a login, {login}", GOT and GOT[0][1] == "Basic "
              + base64.b64encode(word.encode()).decode(), GOT)
    srv.shutdown()
    fields = {}
    for u in ("http://a.example/x", "http://a.example/x?a+b"):
        s, d = saved("webhook", webhook_url=u)
        asked, _ = sent(st.webhook_url(st.view(s, d), "complete", st.Env()))
        kw = asked[0][2]
        fields[u] = (sorted(json.loads(kw["data"])),
                     kw["headers"]["Content-Type"])
    check("both senders give the same fields", len(
        set(map(str, fields.values()))) == 1, fields)
    s, d = saved("webhook", webhook_url="http://münchen.example/x")
    asked, ok = sent(st.webhook_url(st.view(s, d), "complete", st.Env()))
    check("a name with letters outside ASCII", ok and asked[0][1]
          == "http://xn--mnchen-3ya.example/x", asked)
    for bad in ("http://192.168.1.300/x", "http://a..example/", "ftp://a/x"):
        _, d = saved("webhook", webhook_url=bad)
        check(f"refused: {bad}", "webhook_url" in problems(d))


def test_email():
    print("Email")
    base = dict(email_host="smtp.example.com", email_port=587,
                email_security="starttls", email_username="me",
                email_password="pw", email_from="me@example.com")
    s, d = saved("email", 'a@x.example; "Doe, J" <j@x.example>',
                 **base)
    v = st.view(s, d)
    check("recipients as they are usually written", not d.get("problem")
          and st.recipients(v) == ["a@x.example", "j@x.example"], problems(d))
    ap = apprise.Apprise()
    ap.add(st.email_url(v))
    check("...all of them for Apprise too", [t[1] for t in ap[0].targets]
          == st.recipients(v), ap[0].targets if len(ap) else None)
    # (Apprise takes o'brien@ for brien@, with a name before it)
    for odd in ("jürgen@x.example", "o'brien@x.example"):
        s, d = saved("email", f"a@x.example, {odd}", **base)
        check(f"{odd} can't be sent to: refused, and named",
              problems(d).get("email_to", "").startswith(odd + ": before"),
              problems(d))
    # Stored by an earlier version with one that can't be sent to
    s["destinations"][0].update(email_to="a@x.example, jürgen@x.example",
                                email_password_for="")
    s["dest_channels"] = {"d1": "a@x.example, jürgen@x.example"}
    got = st.validate({}, s)
    views = st.email_views(got)
    check("...stored: said in red, and the others still get theirs",
          "email_to" in problems(got["destinations"][0]) and len(views) == 1
          and "a%40x.example" in st.email_url(views[0])
          and "rgen" not in st.email_url(views[0]),
          (got["destinations"], len(views)))
    check("...the page: ready, and nothing stopped", st.dest_ready(
        got, got["destinations"][0]) and got["destinations"][0][
            "problem_part"])
    # The System notifications' own recipients
    good, mixed, wrong = "a@x.example", "a@x.example, jürgen@x.example", \
        "jürgen@x.example"
    for printers, own, sent_p, sent_s in (
            (good, mixed, True, True), (mixed, good, True, True),
            (wrong, good, False, True), (good, wrong, True, False),
            (mixed, wrong, True, False), (wrong, mixed, False, True),
            (wrong, "", False, False), (good, good, True, True)):
        s["dest_channels"] = {"d1": printers}
        s["system_channels"] = {"d1": own} if own else {}
        got = st.validate({}, json.loads(json.dumps(s)))
        went = (len(st.email_views(got)) == 1,
                len(st.email_views(st.system_settings(got))) == 1)
        if own == wrong and printers != wrong:
            check("...the page: only the System notifications stop",
                  got["destinations"][0].get("problem_field")
                  == "system_channels" and st.dest_ready(
                      got, got["destinations"][0]), got["destinations"][0])
        check(f"a printer's {printers!r}, the system's {own!r}: sent "
              f"{sent_p}, {sent_s}", went == (sent_p, sent_s),
              (went, got["destinations"][0].get("problems")))
    s["system_channels"] = {}
    for host in ("my_mail", "[fd00::1]", "fd00::1"):
        _, d = saved("email", "a@x.example", **dict(
            base, email_host=host, email_username="me@b.example"))
        check(f"a server Apprise can't read, {host}: refused",
              "email_host" in problems(d), problems(d))
    for field, value in (("email_from", "jürgen@x.example"),
                         ("email_username", "имя"),
                         ("email_password", "пароль"),
                         ("email_host", "smtp..example.com")):
        _, d = saved("email", "a@x.example", **dict(base, **{field: value}))
        check(f"refused at its field: {field}", field in problems(d),
              problems(d))
    _, d = saved("email", "a@x.example", **dict(
        base, email_host="smtp.gmail.com",
        email_password="abcd\u00a0efgh\u00a0ijkl\u00a0mnop"))
    check("Gmail's app password as its page gives it",
          d["email_password"] == "abcd efgh ijkl mnop"
          and not d.get("problem"), problems(d))
    _, d = saved("email", "a@x.example", **dict(
        base, email_password="ab\u00a0cd"))
    check("...elsewhere: that there is something unseen in it",
          "can't be seen" in problems(d).get("email_password", ""),
          problems(d))


def test_kept_secret():
    print("A token stays with the server it was entered for")
    tok = {"ntfy": "tk_" + "a" * 29, "gotify": "A" * 15,
           "homeassistant": "h" * 40, "matrix": "m" * 40, "mqtt": "pw"}
    for host in ("münchen.example", "Example.COM", "a.example.",
                 "[fd00:0:0::5]", "straße.example"):
        for dtype, field in (("ntfy", "server"), ("gotify", "gotify_server"),
                             ("homeassistant", "service_server"),
                             ("matrix", "service_server"),
                             ("mqtt", "service_server")):
            if dtype == "gotify" and "[" in host:
                continue
            at = ("mqtt" if dtype == "mqtt" else "http") + "://" + host
            s, d = saved(dtype, **{field: at, "secret": tok[dtype],
                                   "auth": "token", "service_user":
                                   "me" if dtype == "mqtt" else ""})
            for _ in range(2):
                s = st.validate({"name": "New"}, json.loads(json.dumps(s)))
            d = s["destinations"][0]
            check(f"{dtype}, {host}: kept after two more saves",
                  d["secret"] == tok[dtype] and not problems(d).get("secret"),
                  (d[field], d["secret_for"], problems(d)))
    s, d = saved("ntfy", "x" * 16, server="http://münchen.example",
                 auth="token", secret=tok["ntfy"])
    s = st.validate({"destinations": [dict(
        id="d1", type="ntfy", name="Phone", auth="token",
        server="http://other.example")]}, s)
    check("...and never goes to another", not s["destinations"][0]["secret"])


def test_astray():
    print("The last word: an address Apprise reads as another server's")
    for url, bad in (
            ("ntfy://192.168.1.300/t", True), ("ntfy://ntfy-/t", True),
            ("ntfy://192.168.1.30:8080/t", False), ("ntfys://ntfy.sh/t", False),
            ("mailto://me%40b.example:pw@my_mail:587?from=me@b.example"
             "&to=a@x.example", True),
            ("mailtos://me:pw@smtp.example.com:587?from=me@b.example"
             "&to=a@x.example", False),
            # (a mail provider's domain in place of its server, and an "Other"
            # destination's own address: what Apprise makes of them is right)
            *((f"mailtos://me:pw@{x}:587?from=me@{x}&to=a@x.example", False)
              for x in ("gmx.de", "gmx.net", "hotmail.com", "live.com",
                        "yahoo.ca", "yandex.com", "fastmail.fm", "gmail.com",
                        "outlook.com", "foxmail.com", "sendgrid.com")),
            ("ntfy://mytopic?" + services.MARK, False),
            ("mailtos://me:pw@example.org?smtp=mail.host.example&"
             + services.MARK, False),
            ("ntfys://mytopic?token=tk_x&" + services.MARK, False),
            ("ntfys://me:pw@ntfy.sh/t?" + services.MARK, False),
            ("mailtos://me:pw@gmx.net?" + services.MARK, False),
            ("json://127.0.0.1:80/x", False), ("gotify://a.example/" + "A" * 15,
                                               False)):
        ap = apprise.Apprise()
        added = ap.add(url)
        went = [getattr(x, "smtp_host", None) or getattr(x, "host", None)
                for x in ap]
        # (which Apprise reads one wrong differs: never both sent and wrong)
        if bad:
            want = urllib.parse.urlsplit("x" + url[url.index(":"):]).hostname
            check(f"{url[:34]}: not sent elsewhere", not added
                  or applite.astray(url, ap) or went == [want], went)
        else:
            check(f"{url[:34]}: sent", added and not applite.astray(url, ap),
                  went)


    for a, bad in (
            ("mailtos://steve%40b.example:pw@my_mail:587?to=a@x.example", 1),
            ("mailtos://steve%40gmail.com:pw@my_mail:587?to=a@x.example", 1),
            ("ntfys://ntfy-/printer?token=tk_x", 1),
            ("ntfy://mytopic", 0), ("ntfys://mytopic?token=tk_x", 0),
            ("mailtos://me:pw@hotmail.com", 0),
            ("ntfy://me:pw@my_server/topic", 0)):
        ap = apprise.Apprise()
        astray = ap.add(a) and applite.astray(a + (
            "&" if "?" in a else "?") + services.MARK, ap)
        check(f"Other, {a[:36]}: " + ("refused where Apprise reads another "
              "server" if bad else "taken"), bool(astray) == bool(
                  services.check_address(a)) and (bad or not astray),
              (astray, services.check_address(a)))


def test_unseen():
    print("A tab in a password")
    try:
        saved("ntfy", "workshop_printer_1", server="http://a.example",
              auth="basic", username="me", secret="p\tw")
        check("typed: refused", False)
    except st.ConfigError as e:
        check("typed: refused, naming the field", e.field == "secret"
              and "tab" in str(e), (e.field, str(e)))
    s, _ = saved("ntfy", "workshop_printer_1", server="http://a.example",
                 auth="basic", username="me", secret="pw")
    s["destinations"][0]["secret"] = "p\tw"
    got = st.validate({"name": "New"}, s)
    check("stored (typed into the file): another setting is saved, that "
          "destination waits", got["name"] == "New"
          and "secret" in problems(got["destinations"][0]),
          got["destinations"])
    s, d = saved("webhook", webhook_url="http://a.example/x",
                 name="\u202bباب\u202c")
    check("a destination's name pasted with direction marks: without them",
          d["name"] == "باب", d["name"])


def test_causes():
    print("What went wrong, said right")
    job = dict(at="http://a.example", key="k", to="notify.x", who="",
               mention="", prio="high", group="", buttons=[], title="T",
               body="b", picture=None)
    for kind, answer, want in (
            ("homeassistant", (404, b"{}"), "address"),
            ("homeassistant", (400, b"{}"), "action"),
            ("matrix", (401, b'{"errcode": "M_UNKNOWN_TOKEN"}'), "expired")):
        asked, request = stand_in(answer)
        was, requests.request = requests.request, request
        try:
            getattr(servicesend, {"homeassistant": "_homeassistant",
                                  "matrix": "_matrix"}[kind])(
                servicesend.Job(kind=kind, **dict(
                    job, to="!r:a" if kind == "matrix" else "notify.x")))
            got = ""
        except servicesend.Fail as e:
            got = e.cause
        finally:
            requests.request = was
        check(f"{kind}, {answer[0]}: {want}", got == want, got)
    check("Home Assistant's own answer to an action it doesn't know is told "
          "apart (it has just started: tried again)", services.is_action(
              services.cause("action")) and not services.is_action(
              services.cause("token")) and not services.is_action(""))
    counted, most = services.LIMITS["matrix"]
    check("Matrix: the longest text fits in an event of 64 KB, also one full "
          "of & (sent twice, once as HTML)", not counted
          and most + most * len("&amp;") < 62000, (counted, most))
    check("each of them is found again in the log", all(
        services.cause_of([f"x: {services.cause(n)}"]) == services.cause(n)
        for n in services.CAUSES))


def main():
    assert webhook and webhooksend and mqtt and discordmod
    for t in (test_addresses, test_other_server, test_fields,
              test_links_of_services, test_webhook, test_email, test_kept_secret,
              test_astray, test_unseen,
              test_causes):
        t()
    print(f"\n{COUNT[0] - len(FAILS)} passed, {len(FAILS)} failed")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
