# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""pushraker.settings: validation, the addresses, the store, the move
from the extended firmware's INI settings. Run: python tests/test_settings.py
(also run by test_pushraker.py)."""

import json
import os
import shutil
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))

import pushraker.settings as st  # noqa: E402
from pushraker import webhook  # noqa: E402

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


ENV = st.Env(cameras={"case": {"snapshot": "http://127.0.0.1/webcam/snapshot.jpg",
                               "stream": "/webcam/webrtc"}},
             spoolman_url="http://spoolman:7912",
             error_index_url="https://wiki.example.com/errors", name="U1")


def hook_url(*a):
    """A webhook's address and the fields it is sent, as text."""
    q = dict(x.split("=", 1) for x in
             st.webhook_url(*a).partition("?")[2].split("&"))
    fields = json.loads(webhook.unpack(q["fields"]))
    return webhook.unpack(q["at"]) + " " + "&".join(
        f":{k}={st.quote(v, safe='')}" for k, v in fields.items())


def check_certificate_box():
    """Email's "Don't check the server's certificate": off unless chosen, in
    the file, a backup and the address; nowhere else."""
    mail = dict(st.new_destination("email", "m"), enabled=True, name="Mail",
                email_host="mail.home", email_from="a@x.example")
    other = dict(mail, id="n", name="Other")
    mail["email_check_certificate"] = "false"
    with tempfile.TemporaryDirectory() as tmp:
        store = st.Store(tmp, tmp, "U1")
        s = st.validate(dict(enabled=True, destinations=[mail, other],
                             dest_channels={"m": "b@x.example",
                                            "n": "b@x.example"}),
                        st.defaults("U1"))
        store.save(s)
        with open(store.settings_path, encoding="utf-8") as f:
            text = f.read()
        check("the certificate box: written when ticked, else a comment",
              text.count("\nemail_check_certificate: false\n") == 1
              and text.count("\n# email_check_certificate: true\n") == 1,
              text)
        got = st.Store(tmp, tmp, "U1").load()
        urls = {v["dest_name"] if "dest_name" in v else i: st.email_url(v)
                for i, v in enumerate(st.email_views(got))}
        check("...in that destination's address only",
              ["verify=no" in u for u in urls.values()] == [True, False],
              urls)
        view = st.email_views(got)[0]
        check("...not without encryption", "verify" not in st.email_url(
            dict(view, email_security="none")))
        back = st.backup_settings(json.loads(json.dumps(
            st.backup(got, "9", "x", ""))))
        check("...in a backup", [
            d["email_check_certificate"] for d in back["destinations"]]
            == ["false", "true"], back["destinations"])
        for typed, want in (("no", "false"), ("Off", "false"),
                            ("yes", "true"), ("", "true"), ("x", "true")):
            with open(store.settings_path, "w", encoding="utf-8") as f:
                f.write(text.replace("email_check_certificate: false",
                                     f"email_check_certificate: {typed}", 1))
            d = st.Store(tmp, tmp, "U1").load()["destinations"][0]
            check(f"...typed into the file, {typed!r}",
                  d["email_check_certificate"] == want, d)
        # Gmail and Brevo: the page has no box for them, so it's never off
        for host in ("smtp.gmail.com", "SMTP-Relay.Brevo.com"):
            gmail = dict(mail, email_host=host)
            d = st.validate(dict(enabled=True, destinations=[gmail]),
                            st.defaults("U1"))["destinations"][0]
            with open(store.settings_path, "w", encoding="utf-8") as f:
                f.write(text.replace("email_host: mail.home",
                                     f"email_host: {host}"))
            by_hand = st.Store(tmp, tmp, "U1").load()["destinations"][0]
            check(f"...always checked for {host}",
                  d["email_check_certificate"] == "true"
                  and by_hand["email_check_certificate"] == "true"
                  and "verify" not in st.email_url(dict(
                      view, email_host=host,
                      email_check_certificate="false")), (d, by_hand))


def fresh():
    return st.defaults("U1")


def D(s, kind="push"):
    """The first destination of a kind (push, email, webhook)."""
    return next(d for d in s["destinations"] if st.dest_kind(d["type"]) == kind)


def with_dest(s, kind="push", **kw):
    """The settings with the first destination of a kind changed."""
    out = json.loads(json.dumps(s))
    D(out, kind).update(kw)
    return out


def P(s, kind="push"):
    """The settings as the first destination of a kind sees them (what
    row_url, email_url... take)."""
    return st.view(s, D(s, kind))


def problem_of(call):
    """A save refused, or saved with a destination's problem (kept, and
    not sent to until fixed): its message ("" when neither)."""
    try:
        got = call()
    except st.ConfigError as e:
        return str(e)
    bad = [d for d in got.get("destinations") or [] if d.get("problem")]
    if any(st.configured(dict(
            st.system_settings(got) if d["problem_field"]
            == "system_channels" else got, enabled=True, destinations=[d]))
            for d in bad):
        return ""       # marked, but still sent to: not what's meant
    return bad[0]["problem"] if bad else ""


def bad(data, what, env=ENV):
    msg = problem_of(lambda: st.validate(dict(enabled=True, **data),
                                         fresh(), env))
    check(what, bool(msg), "accepted")


def run_partial_destination_tests():
    print("A destination not fully set up")
    base = st.validate(dict(enabled=True, provider="ntfy",
                            server="https://ntfy.example.com", topic="u1"),
                       fresh(), ENV)
    half = st.validate(dict(server="ftp://x"), base, ENV)
    d = D(half)
    check("saved, its problem and field marked",
          d["server"] == "ftp://x" and d.get("problem")
          and d.get("problem_field") == "server", d)
    check("...and not sent to", not st.push_views(half))
    check("...not written to the file",
          "problem" not in "".join(st.destination_lines(
              half["destinations"])))
    fixed = st.validate(dict(server="https://ntfy.example.com"), half, ENV)
    check("fixed: the problem goes, and it's sent to again",
          not D(fixed).get("problem") and st.push_views(fixed))
    try:
        st.validate(dict(server="https://a\x01b.example"), base, ENV)
        check("control characters are still refused", False)
    except st.ConfigError:
        check("control characters are still refused", True)
    off = with_dest(dict(base, enabled=False), enabled=False, topic="")
    off["dest_channels"] = {}
    got = st.validate({}, off, ENV)
    check("a destination that's off: its missing channel isn't a problem "
          "(issue 26)", not D(got).get("problem"), D(got))
    # A token typed in a save with another problem stays tied to the
    # server it was typed for (code review, beta 2)
    s1 = st.validate(dict(auth="token", secret="tk_abcdefghijklmnop",
                          topic="bad topic!"), base, ENV)
    s2 = st.validate(dict(server="https://evil.example.net", topic="u1"),
                     s1, ENV)
    check("a token typed with another problem: never sent to a server "
          "set later", D(s1)["secret_for"] and not any(
              v["secret"] for v in st.push_views(s2)), D(s2))
    dests = [dict(x) for x in base["destinations"]]
    mail = dict(id="em", type="email", enabled=True, name="Mail",
                email_host="smtp.example.com",
                email_username="me@example.com")
    e2 = st.validate({"destinations": dests + [dict(
        mail, email_password="pw123", email_from="bad")]}, base, ENV)
    e3 = st.validate({"destinations": dests + [dict(
        mail, email_host="smtp.evil.example", email_from="me@example.com",
        email_to="me@example.com")]}, e2, ENV)
    m2 = [x for x in e2["destinations"] if x["id"] == "em"][0]
    m3 = [x for x in e3["destinations"] if x["id"] == "em"][0]
    check("an email password typed with another problem: tied to its "
          "server", m2["email_password_for"].startswith("smtp.example.com")
          and not m3["email_password"], m3)
    check("a password with other letters: said only where one is used", [
        any(e.field == "email_password" for e in st.validate_email(dict(
            st.defaults("U1"), email_enabled=True, email_username=user,
            email_security=next(iter(st.EMAIL_SECURITY)),
            email_port=25, email_from="a@home.example",
            email_to="a@home.example",
            email_host="mail.home.example", email_password="gr\u00fcn")))
        for user in ("", "me@example.com")] == [False, True])
    # Moved to a server without a login: the old one's token or password
    # goes, and that isn't a problem
    ok = dict(mail, email_from="me@example.com", email_to="me@example.com",
              email_password="pw123")
    first = st.validate({"destinations": [
        dict(id="n1", type="ntfy", enabled=True, name="N", auth="token",
             server="https://a.example", secret="tk_old"),
        dict(id="s1", type="gotify", enabled=True, name="G",
             gotify_server="https://a.example", secret="Aold_token12345"),
        ok]}, dict(st.defaults("U1"), dest_channels={"n1": "a", "s1": "b"}), ENV)
    then = [dict(id="n1", type="ntfy", enabled=True, name="N", auth="none",
                 server="https://b.example"),
            dict(id="s1", type="mqtt", enabled=True, name="G",
                 service_server="10.0.0.9"),
            dict(ok, email_host="mail.home", email_username="",
                 email_password="")]
    got = st.validate({"destinations": then}, first, ENV)["destinations"]
    check("moved to a server without a login: no problem, and nothing of the "
          "old login is kept", not any(d.get("problem") or d["secret"]
                                       or d["email_password"] for d in got),
          [(d["type"], d.get("problem")) for d in got])
    e4 = st.validate({"destinations": dests + [dict(
        mail, email_password="Grün-1", email_from="me@example.com",
        email_to="me@example.com")]}, base, ENV)
    m4 = [x for x in e4["destinations"] if x["id"] == "em"][0]
    check("an email password with a letter that can't be sent is said",
          m4.get("problem_field") == "email_password"
          and "English letters" in m4["problem"], m4.get("problem"))
    # A failed Telegram chat lookup: saved with its problem, not refused
    find = st.telegram_find_chat

    def no_chat(v):
        if v["provider"] == "telegram":
            raise st.ConfigError("Send the bot a message first")
        return ""
    st.telegram_find_chat = no_chat
    try:
        tg = st.validate({"destinations": [dict(x) for x in base[
            "destinations"]] + [dict(id="tg", type="telegram",
                                     enabled=True, name="TG",
                                     secret="123456:abcdefghijklmnopqrstuvwxyzABCDEFGHI")]},
            base, ENV)
        st.dest_lookups(tg)
        t = [x for x in tg["destinations"] if x["id"] == "tg"][0]
        check("a failed Telegram chat lookup: kept, marked, not sent to",
              t.get("problem_field") == "telegram_chat"
              and all(v["provider"] != "telegram"
                      for v in st.push_views(tg)), t)
        check("...after a restart: marked again at load, to be looked up "
              "again", t.get("lookup_failed") and (lambda d: d.get(
                  "problem_field") == "telegram_chat" and d[
                      "lookup_failed"])(st.mark_problems(
                  {**json.loads(json.dumps(tg)), "destinations": [
                      {k: v for k, v in x.items()
                       if k not in st.PROBLEM_KEYS + ("lookup_failed",)}
                      for x in tg["destinations"]]}, ENV)["destinations"][-1]),
              t)
        st.telegram_find_chat = lambda v: v.update(telegram_chat="42") \
            or "found" if v["provider"] == "telegram" else ""
        st.dest_lookups(tg)
        t = [x for x in tg["destinations"] if x["id"] == "tg"][0]
        check("...looked up again and found: unmarked, its chat kept",
              not t.get("lookup_failed") and not t.get("problem")
              and t["telegram_chat"] == "42", t)
    finally:
        st.telegram_find_chat = find
    both = with_dest(dict(base, console="sometimes"), server="ftp://x")
    m = st.mark_problems(json.loads(json.dumps(both)), ENV)
    check("another setting refused too: the broken destination is still "
          "marked (code review)", D(m).get("problem_field") == "server"
          and not st.push_views(m), D(m))
    check("...and with usable()'s fallback",
          D(st.usable(json.loads(json.dumps(both)), ENV)[0]).get("problem"))
    check("a backup isn't sent through a destination with a problem",
          st.backup_targets(m)["push_dest"] == "", st.backup_targets(m))
    hand = [dict(x) for x in base["destinations"]] + [dict(
        id="em", type="email", enabled=True, name="Mail",
        email_host="smtp.evil.example", email_port=587,
        email_security="starttls", email_username="me@example.com",
        email_password="pw123",
        email_password_for="smtp.example.com|587|starttls|me@example.com")]
    st._check_scopes(hand[-1])
    check("an email server changed by hand drops its password, as a push "
          "secret's", not hand[-1]["email_password"], hand[-1])
    stored = with_dest(base, server="ftp://x")
    marked = st.mark_problems(json.loads(json.dumps(stored)), ENV)
    check("stored settings: the problem is marked at load (not sent to)",
          D(marked).get("problem") and not st.push_views(marked))


def run_settings_tests():
    print("pushraker.settings")
    bad(dict(provider="ntfy", server="ftp://x", topic="u1"),
        "rejects a server that isn't http(s)")
    bad(dict(provider="ntfy", server="https://ntfy.sh", topic="short"),
        "rejects a short topic on the public server")
    bad(dict(provider="telegram", secret="nope"), "rejects a bad bot token")
    # Dryer rows: on by default; the humidity limit 10 to 90 %, sent to
    # the component only with Dryer humidity high on
    d = fresh()
    check("Dryer rows: on by default, humidity limit 40 %",
          all(d["rows"][r]["enabled"] for r in
              ("dryer_done", "dryer_fault", "dryer_lost", "dryer_humid"))
          and d["dryer_humidity"] == 40, d["dryer_humidity"])
    bad(dict(dryer_humidity=95), "Dryer humidity high: rejects 95 %")
    bad(dict(dryer_humidity="wet"), "...and a word")
    check("MMU humidity high: on, 40 %", d["rows"]["mmu_humid"]["enabled"]
          and d["mmu_humidity"] == 40)
    bad(dict(mmu_humidity=95), "...rejects 95 %")
    bad(dict(mmu_humidity="wet"), "...and a word")
    dh = st.validate(dict(enabled=True, provider="ntfy",
                          server="https://ntfy.example.com", topic="u1",
                          dryer_humidity="35",
                          rows={"dryer_humid": {"enabled": True}}),
                     fresh(), ENV)
    dopts = st.render_options(dh, ENV)
    check("...35 % with the row on: given to the component",
          dh["dryer_humidity"] == 35 and dopts.get("dryer_humidity") == "35"
          and "dryer_humid" in dopts, dopts.get("dryer_humidity"))
    mh = st.render_options(st.validate(dict(
        enabled=True, provider="ntfy", server="https://ntfy.example.com",
        topic="u1", mmu_humidity="55",
        rows={"mmu_humid": {"enabled": True}}), fresh(), ENV), ENV)
    check("...MMU humidity high's limit too", mh.get("mmu_humidity") == "55"
          and "mmu_humid" in mh, mh)
    check("...not with it off", "dryer_humidity" not in st.render_options(
        st.validate(dict(enabled=True, provider="ntfy",
                         server="https://ntfy.example.com", topic="u1",
                         rows={"dryer_humid": {"enabled": False}}),
                    fresh(), ENV), ENV))
    check("...and exported with its notification",
          st.ROW_OPTIONS.get("dryer_humid") == ("dryer_humidity",))
    bad(dict(provider="gotify", gotify_server="ftp://x", secret="A" * 15),
        "Gotify: rejects a server that isn't http(s)")
    bad(dict(provider="gotify", gotify_server="https://g.example.com:99999",
             secret="A" * 15), "Gotify: rejects a port out of range")
    bad(dict(provider="gotify", gotify_server="https://g.example.com",
             secret="no"), "Gotify: rejects a bad app token")
    g = st.validate(dict(enabled=True, provider="gotify",
                         gotify_server="https://g.example.com:8443/gotify/",
                         secret="AbC.dEf-123_xyz", printer_url="http://u1",
                         camera="case"), fresh(), ENV)
    gurl = st.row_url(P(g), "error", "max", ENV)
    check("Gotify: URL with port, path, priority and Markdown",
          gurl == "gotifys://g.example.com:8443/gotify/AbC.dEf-123_xyz"
                  "?priority=emergency&format=markdown", gurl)
    gopts = st.render_options(g, ENV)
    check("Gotify: no pictures, links in the text",
          gopts["error"].startswith("none, gotifys://g.example.com:8443/")
          and gopts["web_ui_url"] == "http://u1/"
          and gopts["camera_url"] == "http://u1/webcam/webrtc", gopts)
    st.validate(dict(provider="telegram", secret="12345:" + "A" * 35,
                     telegram_chat="123", printer_url="http://100.64.0.10"),
                fresh(), ENV)
    st.validate(dict(provider="ntfy", server="https://ntfy.example.com",
                     topic="u1", printer_url="http://u1"), fresh(), ENV)
    check("a dot-less printer host is fine for the other services", True)
    tg = dict(enabled=True, provider="telegram", secret="12345:" + "A" * 35,
              telegram_chat="123", printer_url="http://u1/", camera="case")
    s = st.validate(tg, fresh(), ENV)
    check("Telegram: a dot-less printer URL is saved as entered (the page "
          "warns)", st.links(s, "test", ENV)[0] == ("Web UI", "http://u1/"),
          st.links(s, "test", ENV))
    bad(dict(provider="discord", secret="https://example.com/x"),
        "rejects a URL that isn't a Discord webhook")

    s = st.validate(dict(enabled=True, provider="ntfy",
                         server="https://ntfy.example.com", topic="u1",
                         printer_url="http://u1", camera="case"), fresh(), ENV)
    opts = st.render_options(s, ENV)
    check("options list the enabled notifications",
          opts["started"].startswith("render, pntfy://ntfy.example.com/u1"),
          opts.get("started"))
    pp = st.Env(cameras=ENV.cameras, preprint=True)
    check("pre-print calibrations finished: a row of its own, on "
          "printers that have them",
          "preprint_done" not in opts
          and st.render_options(s, pp).get("preprint_done", "").startswith(
              "render, pntfy://ntfy.example.com/u1")
          and "preprint_done" not in st.render_options(dict(s, rows=dict(
              s["rows"], preprint_done=dict(s["rows"]["preprint_done"],
                                            enabled=False))), pp))
    m = st.parse_section({"started": "on, high, email",
                          "preprint_done": "true",
                          "timezone": "Europe/Athens"}, st.defaults("U1"))
    check("before its row: preprint_done: true takes Print started's "
          "settings; the saved time zone was the browser's",
          m["rows"]["preprint_done"] == dict(enabled=True, priority="high",
                                             email=True, to=None)
          and m["timezone"] == "browser"
          and m["browser_timezone"] == "Europe/Athens"
          and st.time_zone(m) == "Europe/Athens",
          (m["rows"]["preprint_done"], m["timezone"], m["browser_timezone"]))
    m = st.parse_section({"preprint_done": "false"}, st.defaults("U1"))
    check("...and false turns it off",
          not m["rows"]["preprint_done"]["enabled"]
          and not m["rows"]["preprint_done"]["email"])
    t = st.defaults("U1")
    t.update(provider="telegram", templates={"error": {"topic": "u1-errors"}},
             custom=[dict(st.CUSTOM_DEFAULT, name="bed", topic="7")])
    check("Telegram: the notifications whose topic isn't an ID",
          st.topics_not_for(t) == ["Error"], st.topics_not_for(t))
    check("...none on ntfy", st.topics_not_for(dict(t, provider="ntfy")) == [])
    m = st.parse_section({"timezone": "Europe/London",
                          "browser_timezone": "Europe/Athens"},
                         st.defaults("U1"))
    check("a time zone of its own wins over the browser's",
          st.time_zone(m) == "Europe/London")
    comp = open(os.path.join(HERE, "..", "src", "pushraker",
                             "component.py")).read()
    known = set(re.findall(r'(?:get|num)\(\s*"(\w+)"', comp))
    rows = {k for k in opts if k.split("_names")[0].split("_email")[0]
            .split("_webhook")[0]
            in st.ROW_IDS or k.startswith("macro_") or "@" in k}
    check("every option is one the component reads",
          set(opts) - rows <= known, sorted(set(opts) - rows - known))
    check("a template may set its own priority: the row's push address at "
          "each other priority",
          opts["paused"].startswith("snapshot, pntfy://")
          and "priority=max" in opts["paused@max"]
          and "paused@default" not in opts and "paused_email@max" not in opts,
          sorted(k for k in opts if k.startswith("paused")))
    check("print-by-object goes to the component",
          opts["complete_objects"] == "each"
          and opts["first_layer_objects"] == "each")
    check("the error index link comes from the environment (the harness)",
          "Error%20page" in opts["error"] and "wiki.example.com" in opts["error"]
          and "Error%20page" not in st.render_options(
              s, st.Env(cameras=ENV.cameras)).get("error", ""), opts["error"])
    bad(dict(provider="ntfy", server="https://ntfy.example.com", topic="u1",
             first_layer_objects="sometimes"),
        "rejects a bad print-by-object setting")
    check("Mainsail sidebar link: hidden by default",
          st.defaults("U1")["mainsail_link"] == "hidden")
    bad(dict(provider="ntfy", server="https://ntfy.example.com", topic="u1",
             mainsail_link="maybe"),
        "rejects a Mainsail sidebar link that isn't shown or hidden")
    shw = st.validate(dict(mainsail_link="shown"), fresh(), ENV)
    check("...shown is kept, written to pushraker.conf and read back",
          shw["mainsail_link"] == "shown"
          and "mainsail_link: shown\n" in st.section_lines(shw)
          and st.parse_section({"mainsail_link": "shown"},
                               st.defaults("U1"))["mainsail_link"]
          == "shown")
    check("Klipper console: every line by default (as before the setting)",
          st.defaults("U1")["console"] == "all" and opts["console"] == "all")
    check("...failures and none go to the component",
          st.render_options(dict(s, console="failures"), ENV)["console"]
          == "failures")
    check("...a word in any case, empty for the default",
          st.validate(dict(console="None"), fresh())["console"] == "none"
          and st.validate(dict(console=""), fresh())["console"] == "all")
    bad(dict(provider="ntfy", server="https://ntfy.example.com", topic="u1",
             console="1"),
        "rejects a console setting other than all, failures, none")
    m = st.parse_section({"console": "failures"}, st.defaults("U1"))
    check("...read from pushraker.conf, and written back",
          m["console"] == "failures"
          and "console: failures\n" in st.section_lines(m))
    check("ntfy buttons from the printer URL",
          "view%2C%20Web%20UI%2C%20http%3A%2F%2Fu1%2F" in opts["started"])
    check("no camera: snapshots become no image, no snapshot URL",
          "snapshot_url" not in st.render_options(
              dict(s, camera=""), ENV)
          and st.render_options(dict(s, camera=""), ENV)["paused"]
          .startswith("none, "))
    check("an unknown camera name is the same as none",
          "snapshot_url" not in st.render_options(dict(s, camera="nope"), ENV))
    check("a webcam named internal stays internal (only the old form's "
          "settings are converted)",
          st.validate(dict(camera="internal"), fresh(), ENV)["camera"]
          == "internal")
    check("...and read from pushraker.conf, it stays internal",
          st.parse_section({"camera": "internal"}, fresh())["camera"]
          == "internal")
    hv = st.hook_values(s, ENV)
    check("print hooks: lift and report for complete and cancel, the error "
          "row for a fault cancel", hv == {"complete": 2, "cancelled": 2,
                                           "fault": 2}, hv)
    s2 = dict(s, rows=dict(s["rows"]),
              templates={"complete": {"image": "none"}})
    s2["rows"]["error"] = dict(s2["rows"]["error"], enabled=False)
    hv = st.hook_values(s2, ENV)
    check("...report only without a picture; cancel row when error is off",
          hv == {"complete": 1, "cancelled": 2, "fault": 2}, hv)
    off = dict(s, enabled=False)
    check("nothing enabled: hooks do nothing",
          st.hook_values(off, ENV) == {"complete": 0, "cancelled": 0,
                                       "fault": 0}
          and st.render_options(off, ENV) == {})

    tok = "12345:" + "TESTTOKEN" + "x" * 26   # format only; GitHub wants 8+ digits
    t = st.validate(dict(enabled=True, provider="telegram", secret=tok,
                         telegram_chat="555"), fresh(), ENV)
    url = st.row_url(P(t), "progress_25", "low", ENV)
    check("Telegram: low priority is silent",
          url == f"tgram://{tok}/555?silent=yes", url)
    hook = ("https://discord.com/api/webhooks/1234567890123/"
            "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-abc")
    d = st.validate(dict(enabled=True, provider="discord", secret=hook,
                         discord_mention="everyone"), fresh(), ENV)
    check("Discord: mention only on high/max",
          "ping=everyone" in st.row_url(P(d), "error", "max", ENV)
          and "ping" not in st.row_url(P(d), "complete", "default", ENV))
    w = st.validate(dict(enabled=True, provider="ntfy",
                         server="https://ntfy.example.com", topic="u1",
                         webhook_enabled=True,
                         webhook_url="https://u:p@hooks.example.com/x/abc?k=1",
                         printer_url="http://u1", camera="case"), fresh(), ENV)
    w["rows"]["progress"]["enabled"] = False
    wopts = st.render_options(w, ENV)
    wurl = hook_url(P(w, "webhook"), "complete", ENV)
    check("webhook: JSON sender, own query kept, event, printer, links",
          wurl.startswith("https://u:p@hooks.example.com/x/abc?k=1 ")
          and ":event=complete" in wurl
          and ":printer=U1" in wurl and ":web_ui=http%3A%2F%2Fu1%2F" in wurl,
          wurl)
    for rid, name in (("progress_25", "progress_a"),
                      ("progress_50", "progress_b"),
                      ("progress_75", "progress_c"),
                      ("custom_progress_25", "custom_progress_25")):
        check(f"webhook: {rid} is {name}", f":event={name}&" in
              hook_url(P(w, "webhook"), rid, ENV) + "&")
    bare = st.Env(no_web_page=True)
    check("a printer without a web page: no Web UI button, unless somebody "
          "entered an address", "web_ui" not in hook_url(
              P(w, "webhook"), "complete", bare)
          and "web_ui" in hook_url(P(dict(w, buttons=dict(
              w["buttons"], urls={"ui": ":81/"})), "webhook"), "complete", bare))
    check("webhook is added alongside the push service",
          wopts["complete"].startswith("snapshot, pntfy://")
          and wopts["complete_webhook"].startswith("snapshot, pjson://"))
    check("webhook gets notifications that push and email don't",
          "progress_25_webhook" in wopts and "progress_25" not in wopts)
    hook_only = st.validate(dict(enabled=True, push_enabled=False,
                                 webhook_enabled=True,
                                 webhook_url="http://hooks.local/x"),
                            fresh(), ENV)
    check("a webhook alone is enough",
          st.configured(hook_only)
          and st.hook_values(hook_only, ENV)["complete"] == 1)
    bad(dict(push_enabled=False, webhook_enabled=True,
             webhook_url="ftp://example.com/x"),
        "rejects a webhook that isn't http(s)")
    bad(dict(push_enabled=False), "rejects nothing enabled at all")
    check("push off: no push lines, and the provider's fields aren't checked",
          "started" not in st.render_options(st.validate(
              dict(enabled=True, push_enabled=False, provider="ntfy",
                   server="", email_enabled=True, email_host="smtp.x.com",
                   email_from="a@x.com", email_to="b@x.com"), fresh(), ENV),
              ENV))
    sp = st.validate(dict(enabled=True, provider="ntfy",
                          server="https://ntfy.example.com", topic="u1"),
                     fresh(), ENV)
    no_sp = st.Env(cameras=ENV.cameras)
    check("Spoolman rows only with Spoolman",
          "filament_short" in st.render_options(sp, ENV)
          and "filament_short" not in st.render_options(sp, no_sp)
          and "spool_switch" in st.render_options(sp, no_sp))

    # The store: pushraker.conf (no secrets) + pushraker.secrets (0600)
    work = tempfile.mkdtemp(prefix="pushraker_settings_")
    cfgdir = os.path.join(work, "config")
    store = st.Store(cfgdir, work, name="U1")
    check("no file yet: defaults", not store.exists()
          and store.load()["name"] == "U1" and not store.load()["enabled"])
    tok = st.validate(dict(enabled=True, provider="ntfy",
                           server="https://ntfy.example.com", topic="u1",
                           auth="token", secret="tk_secret123"), fresh(), ENV)
    store.save(tok)
    cfg_text = open(store.settings_path).read()
    sec_text = open(store.secrets_path).read()
    check("pushraker.conf holds no secret; the secrets file does, mode 0600",
          "tk_secret123" not in cfg_text and "tk_secret123" in sec_text
          and oct(os.stat(store.secrets_path).st_mode & 0o777) == "0o600"
          and "\n[pushraker]\n" in cfg_text
          and "\nstarted: on, default, no_email, unchanged=on+default+no_email\n"
          in cfg_text,
          cfg_text[:300])
    back = store.load()
    check("everything comes back", D(back)["secret"] == "tk_secret123"
          and D(back)["secret_for"] == "ntfy|ntfy.example.com"
          and D(back)["server"] == "https://ntfy.example.com"
          and back["rows"] == tok["rows"] and D(back)["auth"] == "token",
          (D(back)["secret_for"], D(back)["auth"]))
    check("unchanged files: nothing changed", not store.changed())
    old_cfg = open(store.settings_path).read()
    old_sec = open(store.secrets_path).read()
    original_write = st.Store._write
    def fail_settings(path, text, mode):
        if path == store.settings_path:
            raise OSError("simulated settings write failure")
        return original_write(path, text, mode)
    st.Store._write = staticmethod(fail_settings)
    failed = False
    try:
        changed = with_dest(tok, secret="tk_replacement")
        store.save(changed)
    except OSError:
        failed = True
    finally:
        st.Store._write = staticmethod(original_write)
    check("failed settings write restores the previous credentials",
          failed and open(store.settings_path).read() == old_cfg
          and open(store.secrets_path).read() == old_sec)

    # ...and when the old secrets can't be put back either: its own error
    def fail_both(path, text, mode):
        if path == store.settings_path or text == old_sec:
            raise OSError("simulated write failure")
        return original_write(path, text, mode)
    st.Store._write = staticmethod(fail_both)
    try:
        store.save(with_dest(tok, secret="tk_replacement"))
        raised = None
    except OSError as e:
        raised = e
    finally:
        st.Store._write = staticmethod(original_write)
        original_write(store.secrets_path, old_sec, 0o600)
    check("...not restored: SecretsNotRestored, which says so",
          isinstance(raised, st.SecretsNotRestored)
          and "could not be restored" in str(raised), raised)
    text = open(store.settings_path).read()
    with open(store.settings_path, "w") as f:
        f.write(text.replace("\nname: U1\n", "\nname: Edited\n", 1))
    os.utime(store.settings_path, None)
    check("a hand edit is noticed and read",
          store.changed() and store.load()["name"] == "Edited")
    sw = st.validate(dict(enabled=False, push_enabled=False,
                          provider="pushover"), back, ENV)
    check("switching services drops the stored secret (never replayed to "
          "another host)", D(sw)["secret"] == "" and not D(sw)["secret_for"])
    e = problem_of(lambda: st.validate(dict(provider="pushover", pushover_user="u" * 30), back,
                    ENV))
    check("...and asks for the new service's own token",
              "The server changed." in e, e)
    moved = st.validate(dict(server="http://NTFY.example.com:8080",
                             auth="basic", username="me"), back, ENV)
    check("the same host (port, scheme, path, auth mode changed) keeps it",
          D(moved)["secret"] == "tk_secret123", D(moved)["secret_for"])
    e = problem_of(lambda: st.validate(dict(server="https://evil.example.net"), back, ENV))
    check("another host: refused, the token is never sent there",
              "The server changed." in e, e)
    off = st.validate(dict(server="https://evil.example.net",
                           enabled=False, push_enabled=False), back, ENV)
    check("...with push off: saved, the token dropped",
          D(off)["secret"] == "" and not D(off)["secret_for"])
    typed = st.validate(dict(server="https://new.example.net",
                             secret="tk_new"), back, ENV)
    check("...a token typed for the new host is kept", D(typed)["secret"] ==
          "tk_new" and D(typed)["secret_for"] == "ntfy|new.example.net")
    old = st.validate({}, with_dest(back, secret_for="ntfy|token|https://"
                               "ntfy.example.com|"), ENV)
    check("...also as saved before (the service with its server)",
          D(old)["secret"] == "tk_secret123"
          and D(old)["secret_for"] == "ntfy|ntfy.example.com")
    bare = st.validate({}, with_dest(back, secret_for="ntfy"), ENV)
    check("...and as saved by 0.3.x (the service alone): bound to the "
          "server saved with it", D(bare)["secret_for"] ==
          "ntfy|ntfy.example.com", D(bare)["secret_for"])
    e = problem_of(lambda: st.validate(dict(server="https://evil.example.net"),
                    with_dest(back, secret_for="ntfy"), ENV))
    check("...which then can't move to another host",
              "The server changed." in e, e)
    e = problem_of(lambda: st.validate({}, with_dest(back, secret_for="ntfy|token|https://a.example|"),
                    ENV))
    check("...an old scope for another host isn't carried over", bool(e), e)
    gt = st.validate(dict(provider="gotify", gotify_server="https://g.example",
                          secret="AbCdEf123456789"), back, ENV)
    e = problem_of(lambda: st.validate(dict(gotify_server="https://h.example"), gt, ENV))
    check("Gotify: the same", "The server changed." in e)
    saved_conf = open(store.settings_path).read()
    with open(store.settings_path, "w") as f:
        f.write(saved_conf.replace("server: https://ntfy.example.com",
                                   "server: https://evil.example.net"))
    by_hand = store.load()
    with open(store.settings_path, "w") as f:
        f.write(saved_conf)
    check("the server changed by hand in the file: the token isn't used "
          "for it", D(by_hand)["server"] == "https://evil.example.net"
          and D(by_hand)["secret"] == "", D(by_hand)["secret_for"])
    store.load()
    check("a notification's own topic also on pushraker's ntfy sender "
          "(pntfy://)", st.with_topic(
              "pntfy://ntfy.example.com/main?priority=high", "other")
          == "pntfy://ntfy.example.com/other?priority=high")
    same = st.validate(dict(topic="u2"), back, ENV)
    check("the same service keeps it", D(same)["secret"] == "tk_secret123")
    mail = dict(enabled=True, provider="ntfy", auth="none",
                server="https://ntfy.example.com", topic="u1",
                email_enabled=True, email_host="smtp.gmail.com",
                email_port=587, email_security="starttls",
                email_username="me@gmail.com", email_password="app-pass",
                email_from="me@gmail.com", email_to="me@gmail.com")
    m = st.validate(mail, fresh(), ENV)
    store.save(m)
    check("email password saved with its scope",
          D(store.load(), "email")["email_password_for"]
          == "smtp.gmail.com|587|starttls|me@gmail.com")
    for change in (dict(email_host="smtp.evil.example"),
                   dict(email_security="none"),
                   dict(email_username="other@gmail.com")):
        e = problem_of(lambda: st.validate(
            dict(mail, email_password="", **change), store.load(), ENV))
        check(f"another {list(change)[0]} never gets the saved password",
              "another server or account" in e, e)
    st.validate(dict(mail, email_password="", email_to="you@gmail.com"),
                store.load(), ENV)
    check("the same server and account keeps it", True)
    st.validate(dict(mail, email_password="new-pass",
                     email_host="smtp.other.example"), store.load(), ENV)
    check("a new password for another host is fine", True)
    store.save(with_dest(with_dest(dict(m, enabled=False), secret=""),
                         "email", email_password="", email_username=""))
    check("no secrets left: the secrets file is removed",
          not os.path.exists(store.secrets_path))

    # The move from the extended firmware's settings
    ext = os.path.join(work, "extended2.cfg")
    with open(ext, "w") as f:
        f.write("[camera]\ninternal: paxx12\n\n[notifications]\nenabled: true\n"
                "provider: ntfy\nserver: https://ntfy.example.com\ntopic: u1\n"
                "auth: token\ncamera: internal\nname: Martha\n"
                "started: off, low, no_image, email\n"
                "complete: on, high, image, no_email\n")
    secrets = os.path.join(work, "moonraker.secrets")
    with open(secrets, "w") as f:
        f.write("[notifications]\nsecret = tk_old\n"
                "secret_for = ntfy|token|https://ntfy.example.com|\n"
                "push_token = tk_old\n")
    moved = st.import_ini(ext, "notifications", secrets, "notifications",
                          name="U1")
    check("extended2.cfg [notifications] + moonraker.secrets are read",
          moved["enabled"] and moved["name"] == "Martha"
          and D(moved)["secret"] == "tk_old" and moved["camera"] == "case"
          and moved["rows"]["started"] == {"enabled": False, "priority": "low",
                                           "email": True, "to": None}
          and moved["templates"]["started"] == {"image": "none"}
          and moved["rows"]["complete"]["priority"] == "high", moved)
    check("...and pass validation as they are",
          not st.stored_error(moved, ENV), st.stored_error(moved, ENV))
    try:
        st.validate(dict(templates={"started": {
            "contents": "{{ job.file }}\n{% if job.queue %}\nx"}}),
                    fresh(), ENV)
        ok, msg = False, "accepted"
    except st.ConfigError as e:
        ok, msg = str(e).startswith("Print started, contents: line "), str(e)
    check("a template Jinja can't read is refused on save, saying where",
          ok, msg)
    t = st.validate(dict(templates={"paused": {
        "contents": st.template_default("paused")["contents"],
        "image": "render"}}), fresh(), ENV)
    check("only what differs from the default is kept",
          t["templates"] == {"paused": {"image": "render"}}, t["templates"])
    t2 = st.validate(dict(templates={"paused": None}), t, ENV)
    check("Reset: back to the default", t2["templates"] == {},
          t2["templates"])
    work2 = tempfile.mkdtemp(prefix="pushraker_tpl_")
    store2 = st.Store(os.path.join(work2, "config"), work2, name="T")
    store2.save(st.validate(dict(templates={"started": {
        "title": "Go {{ machine.name }}", "contents": "a\n\nb",
        "remaining": False, "image": "camera", "camera": "chamber"}}),
        store2.load(), ENV))
    back2 = store2.load()
    check("an edited template goes through pushraker.conf and back",
          back2["templates"]["started"] == {
              "title": "Go {{ machine.name }}", "contents": "a\n\nb",
              "remaining": False, "image": "camera", "camera": "chamber"},
          back2["templates"])
    check("the status card: on by default for every notification and "
          "custom notification", st.template_default("started")["card"]
          is True and st.CUSTOM_DEFAULT["card"] is True)
    store2.save(st.validate(dict(
        templates={"started": {"card": False}},
        custom=[{"name": "door", "title": "t", "card": False}]),
        store2.load(), ENV))
    text2 = open(os.path.join(work2, "config", "pushraker.conf")).read()
    back3 = store2.load()
    check("...turned off: started_card: false and card: false in "
          "pushraker.conf, and read back",
          "started_card: false" in text2 and "\ncard: false" in text2
          and back3["templates"]["started"].get("card") is False
          and back3["custom"][0]["card"] is False, text2)
    check("0.3.1's first_layer method name is read as slicer_first_layer",
          st.validate(dict(time_left="first_layer"), fresh())["time_left"]
          == "slicer_first_layer")
    check("older settings: provider none means push off",
          not st.migrate_destinations({"provider": "none",
                                       "server": "https://n.example.com",
                                       "topic": "u1"})[0]["enabled"])
    view = st.public_view(moved, ENV, False, "0.1.0")
    check("the page never sees a secret",
          D(view)["secret"] == "" and D(view)["has_secret"]
          and "secret_for" not in D(view) and view["meta"]["cameras"]["case"]
          == {"snapshot": True, "stream": True}
          and view["meta"]["summary"] == "Enabled: ntfy", view["meta"])
    return _failures


def run_destination_tests():
    """Destinations: several of each kind, each its own line; stored in
    their own sections; shared in standalone; the old request shape."""
    print("destinations")
    nd = st.new_destination
    s = dict(fresh(), enabled=True, destinations=[
        dict(nd("ntfy", "a"), server="https://ntfy.example.com", topic="u1"),
        dict(nd("telegram", "b", "Phone"), secret="12345:" + "A" * 35,
             telegram_chat="7"),
        dict(nd("ntfy", "c", "Off"), server="https://n2.example.com",
             topic="u2", enabled=False),
        dict(nd("email", "m"), email_host="smtp.x.com", email_from="a@x.com",
             email_to="b@x.com"),
        dict(nd("email", "m2", "Email 2"), email_host="smtp.y.com",
             email_from="a@y.com", email_to="c@y.com")])
    opts = st.render_options(s, ENV)
    lines = opts["complete"].split("\n")
    check("each push destination that's on is a line of the row's, in order",
          len(lines) == 2 and "pntfy://ntfy.example.com/u1" in lines[0]
          and lines[1].split(", ", 1)[1].startswith("tgram://"), lines)
    check("...and at each other priority, in the same order",
          len(opts["complete@max"].split("\n")) == 2
          and opts["complete@max"].split("\n")[0].startswith("pntfy://"))
    check("each email destination too", len(
        opts["error_email"].split("\n")) == 2, opts.get("error_email"))
    check("one that's off sends nothing", "n2.example.com" not in
          json.dumps(opts))
    check("the summary names them", st.summary(s, ENV)
          == "Enabled: ntfy, Phone, Email, Email 2", st.summary(s, ENV))
    work = tempfile.mkdtemp(prefix="pushraker_dest_")
    store = st.Store(os.path.join(work, "config"), work, name="U1")
    store.save(s)
    text = open(store.settings_path).read()
    back = store.load()
    check("stored as [pushraker destination <id>] sections, read back",
          "[pushraker destination b]\ntype: telegram\nname: Phone\n" in text
          and [d["id"] for d in back["destinations"]]
          == ["a", "b", "c", "m", "m2"]
          and back["destinations"][1]["secret"] == "12345:" + "A" * 35
          and "12345:" not in text, text[-400:])
    shared = st.DestinationStore(os.path.join(work, "shared"))
    one = st.Store(os.path.join(work, "p1"), os.path.join(work, "p1"),
                   shared=shared)
    two = st.Store(os.path.join(work, "p2"), os.path.join(work, "p2"),
                   shared=shared)
    os.makedirs(os.path.join(work, "p1"))
    os.makedirs(os.path.join(work, "p2"))
    os.makedirs(os.path.join(work, "shared"))
    one.save(dict(fresh(), destinations=s["destinations"][:2]))
    seen = two.load()
    check("standalone: the destinations are every printer's",
          [d["id"] for d in seen["destinations"]] == ["a", "b"]
          and "[pushraker destination" not in open(
              one.settings_path).read(), seen["destinations"])
    two.load()
    one.save(dict(fresh(), destinations=s["destinations"][:1]))
    check("...seen by the others", two.changed()
          and len(two.load()["destinations"]) == 1)
    old = st.validate(dict(enabled=True, provider="ntfy",
                           server="https://ntfy.example.com", topic="u1",
                           email_enabled=True, email_host="smtp.x.com",
                           email_from="a@x.com", email_to="b@x.com"),
                      fresh(), ENV)
    check("the old request shape: one push service and one email account "
          "as destinations", [(d["type"], d["enabled"]) for d in
                              old["destinations"]]
          == [("ntfy", True), ("email", True)], old["destinations"])
    again = st.validate(dict(topic="u9"), old, ENV)
    check("...and applied to the first of each kind after",
          len(again["destinations"]) == 2
          and again["destinations"][0]["topic"] == "u9")
    return _failures


def run_hidden_rows_tests():
    """Rows a printer can't produce: off by default and left off the page,
    unless turned on in pushraker.conf; a save from the page keeps them."""
    print("rows a printer can't produce")
    gone = ("calibration", "warning", "power_loss")
    env = st.Env(cameras=ENV.cameras, rows_unavailable=gone)
    d = st.defaults("Hi", gone)
    check("they start off (push and email) on that printer",
          all(not d["rows"][r]["enabled"] and not d["rows"][r]["email"]
              for r in gone) and d["rows"]["error"]["enabled"],
          {r: d["rows"][r] for r in gone})
    check("...and as usual elsewhere",
          st.defaults("U1")["rows"]["warning"]["enabled"])
    meta = {m["id"]: m for m in st.public_view(d, env, False, "0")["meta"]["rows"]}
    check("off and unavailable: hidden on the page",
          all(meta[r]["hidden"] for r in gone) and not meta["error"]["hidden"])
    work = tempfile.mkdtemp(prefix="pushraker_hidden_")
    store = st.Store(os.path.join(work, "config"), work, name="Hi")
    store.unavailable = gone
    store.save(store.load())
    text = open(store.settings_path).read()
    check("the settings file lists them, off",
          "\nwarning: off, max, no_email, "
          "unchanged=off+max+no_email\n" in text, text[-400:])
    with open(store.settings_path, "w") as f:
        f.write(text.replace("\nwarning: off, max, no_email, "
                             "unchanged=off+max+no_email\n",
                             "\nwarning: on, max, no_email, "
                             "unchanged=off+max+no_email\n"))
    edited = store.load()
    meta = {m["id"]: m for m in st.public_view(edited, env, False, "0")
            ["meta"]["rows"]}
    check("turned on by hand: shown on the page",
          not meta["warning"]["hidden"] and meta["warning"]["available"] is False
          and meta["calibration"]["hidden"])
    # The page sends only the rows it shows; a hidden one keeps its setting
    edited["rows"]["calibration"]["email"] = False
    page_rows = {rid: dict(edited["rows"][rid]) for rid in st.ROW_IDS
                 if rid not in ("calibration", "power_loss")}
    page_rows["error"]["priority"] = "high"
    saved = st.validate(dict(enabled=True, provider="ntfy",
                             server="https://ntfy.example.com", topic="hi",
                             rows=page_rows), edited, env)
    store.save(saved)
    back = store.load()
    check("a save from the page keeps the rows it doesn't show, and the "
          "hand-enabled one",
          back["rows"]["warning"]["enabled"]
          and not back["rows"]["calibration"]["enabled"]
          and back["rows"]["error"]["priority"] == "high", back["rows"]["warning"])
    check("...and the hand-enabled row is sent like any other",
          "warning" in st.render_options(back, env))
    return _failures


def run_installer_tests():
    """python -m pushraker install/uninstall on printer.cfg and moonraker.conf."""
    print("pushraker installer")
    import pushraker.__main__ as cli
    work = tempfile.mkdtemp(prefix="pushraker_install_")
    cfg = os.path.join(work, "printer.cfg")
    saved = ("[printer]\nkinematics: corexy\n\n"
             "#*# <---------------------- SAVE_CONFIG ---------------------->\n"
             "#*# DO NOT EDIT THIS BLOCK OR BELOW. The contents are auto-generated.\n"
             "#*#\n#*# [probe]\n#*# z_offset = 1.234\n")
    with open(cfg, "w") as f:
        f.write(saved)
    cli.ensure_section(cfg, "include pushraker.cfg", "[include pushraker.cfg]\n", "")
    text = open(cfg).read()
    check("the include goes before Klipper's SAVE_CONFIG block",
          text.index("[include pushraker.cfg]") < text.index("#*# <---")
          and text.endswith("#*# z_offset = 1.234\n")
          and "\n\n[include pushraker.cfg]\n\n#*# <---" in text, text)
    check("...and only once", not cli.ensure_section(
        cfg, "include pushraker.cfg", "[include pushraker.cfg]\n", ""))
    cli.drop_section(cfg, "include pushraker.cfg", "")
    text = open(cfg).read()
    check("uninstall removes just that line; the saved calibration stays",
          "[include" not in text and "#*# z_offset = 1.234" in text
          and "[printer]\nkinematics: corexy" in text, text)
    moon = os.path.join(work, "moonraker.conf")
    with open(moon, "w") as f:
        f.write("[server]\nhost: 0.0.0.0\n")
    cli.ensure_section(moon, "push_notifications", "[push_notifications]\nname: X\n", "")
    cli.ensure_section(moon, "push_notifications", "[push_notifications]\nname: Y\n", "")
    cli.drop_section(moon, "push_notifications", "")
    check("a section is added once and removed whole",
          open(moon).read() == "[server]\nhost: 0.0.0.0\n\n",
          repr(open(moon).read()))
    # The import of older settings: provider none, bad printer URL
    check("provider none (older settings) becomes push off with a valid provider",
          [(d["type"], d["enabled"]) for d in st.migrate_destinations(
              {"provider": "none", "server": "https://n.example.com",
               "topic": "u1"})] == [("ntfy", False)])
    for url in ("http://u1:99999", "http://[::1"):
        try:
            st.validate(dict(enabled=True, provider="telegram",
                             secret="12345:" + "A" * 35, telegram_chat="1",
                             printer_url=url), fresh(), ENV)
            check(f"a printer URL that urlparse chokes on ({url}) is refused", False)
        except st.ConfigError:
            check(f"a printer URL that urlparse chokes on ({url}) is refused", True)
        except ValueError as e:
            check(f"a printer URL that urlparse chokes on ({url}) is refused", False,
                  f"ValueError {e}")
    # The printer's app as the UI link (Bambu Handy)
    handy = "bambulab://bbl/home"
    v = st.validate(dict(enabled=True, provider="telegram",
                         secret="12345:" + "A" * 35, telegram_chat="1",
                         printer_url=handy), fresh(), ENV)
    app_env = st.Env(app_urls=[{"menu": "Bambu Handy", "button": "Handy app",
                                "url": handy, "default": True}])
    check("an app link as the UI link: accepted, its button named for it, "
          "no live camera under it",
          v["printer_url"] == handy and st.links(v, "complete", app_env)
          == [("Handy app", handy)], st.links(v, "complete", app_env))
    for url in ("intent://#Intent;package=a.b;end", "javascript://x",
                "file:///etc", "bambulab://bbl?x=1", "bambulab://bbl;x"):
        try:
            st.validate(dict(enabled=True, provider="telegram",
                             secret="12345:" + "A" * 35, telegram_chat="1",
                             printer_url=url), fresh(), ENV)
            check(f"refused as a UI link: {url}", False)
        except st.ConfigError:
            check(f"refused as a UI link: {url}", True)
    # The Live Camera link: pushraker's live view, an address, or none
    env_b = st.Env(bridge_url="http://192.168.1.20:4665/p/a1/live",
                   app_urls=app_env.app_urls)
    v = st.validate(dict(enabled=True, provider="telegram",
                         secret="12345:" + "A" * 35, telegram_chat="1",
                         printer_url=handy, live_camera="bridge"),
                    fresh(), ENV)
    check("Live Camera: pushraker's live view next to the Handy app button",
          st.links(v, "complete", env_b) == [
              ("Handy app", handy),
              ("Live Camera", "http://192.168.1.20:4665/p/a1/live")],
          st.links(v, "complete", env_b))
    check("...none while pushraker's address isn't set",
          st.links(v, "complete", app_env) == [("Handy app", handy)],
          st.links(v, "complete", app_env))
    v2 = st.validate(dict(v, live_camera="http://cam.lan:8080/"), v, ENV)
    check("...or an address of your own",
          ("Live Camera", "http://cam.lan:8080/") in
          st.links(v2, "complete", env_b))
    try:
        st.validate(dict(v, live_camera="javascript://x"), v, ENV)
        check("a Live Camera link that isn't an address is refused", False)
    except st.ConfigError:
        check("a Live Camera link that isn't an address is refused", True)
    # 0.1.x installed [push_notifications] and push_notifications.py
    import contextlib
    import io as _io
    root = tempfile.mkdtemp(prefix="pushraker_rename_")
    comps = os.path.join(root, "moonraker", "moonraker", "components")
    os.makedirs(comps)
    cfgd = os.path.join(root, "printer_data", "config")
    os.makedirs(cfgd)
    open(os.path.join(comps, "push_notifications.py"), "w").write("# old\n")
    with open(os.path.join(cfgd, "moonraker.conf"), "w") as f:
        f.write("[server]\nhost: 0.0.0.0\n\n[push_notifications]\nname: Old\n")
    open(os.path.join(cfgd, "printer.cfg"), "w").write("[printer]\n")
    with contextlib.redirect_stdout(_io.StringIO()):
        cli.main(["install", "--moonraker-dir", os.path.join(root, "moonraker"),
                  "--data-dir", os.path.join(root, "printer_data"), "--name", "X"])
    moon = open(os.path.join(cfgd, "moonraker.conf")).read()
    check("install: [pushraker] and pushraker.py replace 0.1.x's names",
          "[pushraker]" in moon and "[push_notifications]" not in moon
          and os.path.exists(os.path.join(comps, "pushraker.py"))
          and not os.path.exists(os.path.join(comps, "push_notifications.py")),
          moon)
    include_dir = os.path.join(root, "printer_data", "moonraker_includes")
    os.makedirs(include_dir)
    with open(os.path.join(cfgd, "moonraker.conf"), "w") as f:
        f.write("[server]\nhost: 0.0.0.0\n\n"
                "[push_notifications]\nname: Old\n")
    with contextlib.redirect_stdout(_io.StringIO()):
        cli.main(["install", "--moonraker-dir", os.path.join(root, "moonraker"),
                  "--data-dir", os.path.join(root, "printer_data"),
                  "--moonraker-include-dir", include_dir])
    moon = open(os.path.join(cfgd, "moonraker.conf")).read()
    check("install with include directory removes the obsolete section",
          "[push_notifications]" not in moon
          and os.path.isfile(os.path.join(include_dir, "pushraker.cfg")), moon)

    # A flat Moonraker with moonraker.conf in the firmware (the Creality
    # Hi): what install.py passes
    hi = tempfile.mkdtemp(prefix="pushraker_flat_")
    mdir = os.path.join(hi, "usr", "share", "moonraker")
    os.makedirs(os.path.join(mdir, "components"))
    conf = os.path.join(mdir, "moonraker.conf")
    original = "[server]\nport: 7125\n\n[history]\n"
    open(conf, "w").write(original)
    data = os.path.join(hi, "printer_data")
    os.makedirs(os.path.join(data, "config"))
    pcfg = os.path.join(data, "config", "printer.cfg")
    open(pcfg, "w").write("[printer]\n")
    args = ["--moonraker-dir", mdir, "--data-dir", data,
            "--moonraker-conf", conf, "--no-klipper",
            "--backup", ".bak-pushraker", "--site-packages", "/x/lib"]
    out = _io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = cli.main(["install"] + args)
    shim = os.path.join(mdir, "components", "pushraker.py")
    check("the backup is reported, with where it is",
          f"Backed up {conf} to {conf}.bak-pushraker" in out.getvalue(),
          out.getvalue())
    os.environ["PUSHRAKER_INSTALLER"] = "1"
    out = _io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            cli.main(["install"] + args)
    finally:
        del os.environ["PUSHRAKER_INSTALLER"]
    check("run by install.py: no 'restart Moonraker' advice (it restarts)",
          "Restart Moonraker" not in out.getvalue(), out.getvalue())
    check("flat layout: the component file goes in <moonraker-dir>/components",
          rc == 0 and os.path.isfile(shim)
          and "'/x/lib'" in open(shim).read()
          and "sys.path.append" in open(shim).read())
    check("...moonraker.conf backed up before the change, then [pushraker] added",
          open(conf + ".bak-pushraker").read() == original
          and "[pushraker]" in open(conf).read())
    check("--no-klipper: printer.cfg and the macro file left alone",
          open(pcfg).read() == "[printer]\n" and not os.path.exists(
              os.path.join(data, "config", "pushraker.cfg"))
          and not os.path.exists(pcfg + ".bak-pushraker"))
    with open(conf) as f:
        edited = f.read().replace("port: 7125\n", "port: 7125\n# the user's own edit\n")
    open(conf, "w").write(edited)
    with contextlib.redirect_stdout(_io.StringIO()):
        cli.main(["install"] + args)
    check("installed again: nothing changes, the first backup stays the original",
          open(conf + ".bak-pushraker").read() == original
          and open(conf).read().count("[pushraker]") == 1)
    theme = os.path.join(data, "config", ".theme")
    os.makedirs(theme, exist_ok=True)
    navi = os.path.join(theme, "navi.json")
    import json as _json
    from pushraker import sidebar as _sb
    other = {"title": "Wiki", "href": "https://wiki.example.com"}
    with open(navi, "w") as f:
        _json.dump([other, _sb.entry()], f)
    # Macros added from the page: uninstall leaves do-nothing stand-ins,
    # still included, so a PRINT_END that calls them keeps working
    mfile = os.path.join(data, "config", "pushraker.cfg")
    open(mfile, "w").write("[gcode_macro _PUSHRAKER_HOOKS]\ngcode:\n")
    open(pcfg, "w").write("[printer]\n[include pushraker.cfg]\n")
    with contextlib.redirect_stdout(_io.StringIO()):
        cli.main(["uninstall"] + args)
    from pushraker import macros as _mac
    check("uninstall: the macros become do-nothing stand-ins, included as "
          "they were (the plain name: a Creality can't have the pattern)",
          _mac.is_stub(open(mfile).read())
          and open(pcfg).read() == "[printer]\n[include pushraker.cfg]\n",
          open(pcfg).read())
    check("uninstall: the Mainsail sidebar link goes, other links stay",
          _json.load(open(navi)) == [other], open(navi).read())
    check("uninstall: component file and section gone, the rest kept",
          not os.path.exists(shim) and "[pushraker]" not in open(conf).read()
          and "# the user's own edit" in open(conf).read()
          and open(conf + ".bak-pushraker").read() == original)
    a = cli.parse(["install", "--moonraker-dir", mdir,
                   "--components-dir", "/elsewhere"])
    check("--components-dir wins", cli.components_dir(a) == "/elsewhere")
    return _failures


def run_backup_model_tests():
    print("Which printer model a backup is from")
    check("from: the model it names",
          st.backup_model({"from": {"printer": "Creality Hi"}})
          == "Creality Hi")
    check("no from: a U1's (only U1s made those)",
          st.backup_model({"settings": {}}) == "Snapmaker U1")
    check("from without a printer: unknown", st.backup_model(
        {"from": {"pushraker": "0.4"}}) == "")
    check("another model", st.other_model(
        {"from": {"printer": "Snapmaker U1"}}, "Creality Hi"))
    check("same model, any case", not st.other_model(
        {"from": {"printer": "creality hi"}}, "Creality Hi"))
    check("unknown: not another model", not st.other_model(
        {"from": {}}, "Creality Hi") and not st.other_model("x", "Hi"))


def run_restore_notes_tests():
    """What the Restore dialog says before restoring (settings.RESTORE_NOTES)."""
    print("Restore notes")
    s = st.defaults("Hi")
    b = st.backup(s, "0.3.7.1", "2026-11-21T00:00:00", model="Creality Hi")
    check("a backup says where it is from",
          b["from"] == {"pushraker": "0.3.7.1", "printer": "Creality Hi"})
    check("same pushraker, same printer, nothing hidden: no lines",
          st.restore_notes(b, "0.3.7.1", "Creality Hi") == [])
    check("a local build of the same version counts as the same",
          st.restore_notes(b, "0.3.7.1+multiprinter", "Creality Hi") == [])
    old = dict(b, **{"from": {"pushraker": "0.3.6", "printer": "Creality Hi"}})
    check("older", st.restore_notes(old, "0.3.7.1", "Creality Hi")
          == ["Backup from Pushraker 0.3.6 (older)."])
    new = dict(b, **{"from": {"pushraker": "0.3.9", "printer": "Creality Hi"}})
    check("newer", st.restore_notes(new, "0.3.7.1", "Creality Hi")
          == ["Backup from Pushraker 0.3.9 (newer)."])
    bare = {k: v for k, v in b.items() if k != "from"}
    check("no \"from\" (made before it existed)",
          st.restore_notes(bare, "0.3.7.1", "Creality Hi")
          == ["Backup from an older Pushraker."])
    u1 = dict(b, **{"from": {"pushraker": "0.3.7.1",
                             "printer": "Snapmaker U1"}})
    check("another printer model",
          st.restore_notes(u1, "0.3.7.1", "Creality Hi")
          == ["Backup from a Snapmaker U1. Some settings may not apply here."])
    el = dict(b, **{"from": {"pushraker": "0.3.7.1",
                             "printer": "Elegoo Neptune 4"}})
    check("...with its article",
          st.restore_notes(el, "0.3.7.1", "Creality Hi")[0]
          .startswith("Backup from an Elegoo"))
    check("rows on in the backup that this printer doesn't show, by name",
          st.restore_notes(b, "0.3.7.1", "Creality Hi",
                           ["chamber_waiting", "driver_hot"])
          == ["Not available on this printer: Waiting for chamber "
              "temperature, Driver running hot."])
    off = json.loads(json.dumps(b))
    off["settings"]["rows"]["driver_hot"].update(enabled=False, email=False)
    check("...only those it has on",
          st.restore_notes(off, "0.3.7.1", "Creality Hi", ["driver_hot"]) == [])
    newer = json.loads(json.dumps(b))
    newer["settings"]["sound"] = "chime"
    newer["settings"]["rows"]["door_open"] = {"enabled": True}
    check("settings this version doesn't know: named, ignored",
          st.restore_notes(newer, "0.3.7.1", "Creality Hi")
          == ["Not used by this version: sound, door_open notification."])
    words = " ".join(st.i18n.t(k) for k in st.RESTORE_NOTES.values()).lower()
    check("...each one's text is there", "backup from pushraker" in words
          and "srv." not in words, words)
    check("the wording never asks the user to set something up",
          not any(w in words for w in ("set up", "configure", "you need",
                                       "you must", "please")))


def run_secret_guard_tests():
    """The settings problem the page shows never carries a secret's value."""
    real = st.validate

    def bad(_old, _s, _env=None):
        raise st.ConfigError("The token is wrong", "secret")
    st.validate = bad
    try:
        got = st.stored_problem({"secret": "tk_live_value"})
    finally:
        st.validate = real
    check("stored problem: a secret field is named, its value never sent",
          got["field"] == "secret" and got["value"] == "", got)


def run_usable_tests():
    """Stored settings validation refuses are made usable, never dropped."""
    print("usable stored settings")
    ok = fresh()
    out, fixes, left = st.usable(ok, ENV)
    check("settings that pass: as they are", out == ok and not fixes
          and not left, (fixes, left))
    out, fixes, left = st.usable(dict(ok, report_interval=3), ENV)
    check("a number below what's allowed: the lowest allowed",
          out["report_interval"] == 5 and not left
          and [(f["field"], f["was"], f["now"]) for f in fixes]
          == [("report_interval", 3, 5)] and "5 to 720" in fixes[0]["why"],
          (fixes, left))
    out, fixes, left = st.usable(dict(ok, report_interval=9000), ENV)
    check("...above: the highest allowed", out["report_interval"] == 720
          and not left, (fixes, left))
    out, fixes, left = st.usable(
        dict(ok, report_interval=3, filament_low_percent=400), ENV)
    check("two refused: both replaced", out["report_interval"] == 5
          and out["filament_low_percent"] == 90 and len(fixes) == 2
          and not left, (fixes, left))
    check("...and what was stored isn't touched", ok["report_interval"]
          == st.defaults()["report_interval"])
    check("...and the result passes", not st.stored_error(out, ENV))
    # Every text setting typed wrong, each beside a number out of range:
    # its own default, and the rest of the file is used
    methods = st.Env(time_methods=[{"id": "slicer"}], time_default="slicer")
    left = {}
    for key, bad in [(k, "\x01") for k in st.STRING_FIELDS] + [
            ("time_left", "guess"), ("progress_marks", "25 50"),
            ("camera", "c" * 99), ("first_layer_objects", "Each"),
            ("complete_objects", "Each"), ("timezone", "Mars!"),
            ("browser_timezone", "Mars!"), ("printer_url", "the printer"),
            ("filament_change_events", "loaded, sold"),
            ("filament_low_grams", 9999)]:
        out, fixes, why = st.usable(dict(fresh(), driver_temp=999,
                                         **{key: bad}), methods)
        if why or out["driver_temp"] != 150 or out[key] == bad:
            left[key] = (why, fixes)
    check("a text setting typed wrong: its default, and the others are "
          "used", not left, left)
    out, fixes, why = st.usable(dict(
        fresh(), filament_change_events="loaded, unloaded"), ENV)
    check("...a space after a comma isn't wrong",
          out["filament_change_events"] == "loaded,unloaded" or
          not fixes and not why, (out["filament_change_events"], fixes, why))
    out, fixes, why = st.usable(dict(fresh(), name="n" * 80,
                                     driver_temp=999), ENV)
    check("...a name that is too long: as much of it as fits",
          out["name"] == "n" * 60 and out["driver_temp"] == 150 and not why,
          (out["name"], why))
    try:
        st.validate({"filament_low_grams": 9999}, fresh(), ENV)
        said = ""
    except st.ConfigError as e:
        said = e.field
    check("Filament alert's grams out of range: that box is named",
          said == "filament_low_grams", said)
    real = st.validate

    def bad(_old, _s, _env=None):
        raise st.ConfigError("A notification's template is wrong")
    st.validate = bad
    try:
        out, fixes, left = st.usable(ok, ENV)
    finally:
        st.validate = real
    check("a problem that isn't one setting's: left, and said",
          out == ok and not fixes and "template is wrong" in left, left)


def run_new_system_row_tests():
    """A system notification a newer Pushraker brings goes to every
    destination of an install that has none stored for it."""
    print("a new system notification")
    import tempfile
    nd = st.new_destination
    s = dict(fresh(), enabled=True, destinations=[
        dict(nd("ntfy", "push"), id="d1", name="ntfy", server="https://n.example"),
        dict(nd("email", "email"), id="d2", name="Mail")])
    for r in s["rows"].values():
        r["to"] = ["d1"]
    with tempfile.TemporaryDirectory() as d:
        store = st.Store(os.path.join(d, "pushraker.conf"),
                         os.path.join(d, "pushraker.secrets"))
        store.save(s)
        with open(store.settings_path) as f:
            text = f.read()
        with open(store.settings_path, "w") as f:
            f.write("".join(ln for ln in text.splitlines(True)
                            if not ln.startswith("pushraker_update")))
        got = store.load()
    check("not in the file yet: to the destinations its default gives it",
          sorted(st.row_to(got, got["rows"]["pushraker_update"],
                           "pushraker_update")) == ["d1"],
          st.row_to(got, got["rows"]["pushraker_update"], "pushraker_update"))
    check("...one the file has keeps its own",
          st.row_to(got, got["rows"]["pushraker_error"],
                    "pushraker_error") == ["d1"])


def run_routing_tests():
    """Each notification's own destinations, each printer's channel, and
    settings from before (push on, email on)."""
    print("routing")
    nd = st.new_destination
    base = dict(fresh(), enabled=True, destinations=[
        dict(nd("ntfy", "a"), server="https://ntfy.example.com", topic="u1"),
        dict(nd("ntfy", "b", "ntfy 2"), server="https://n2.example.com",
             topic="old2"),
        dict(nd("email", "m"), email_host="smtp.x.com", email_from="a@x.com",
             email_to="b@x.com")])
    s = json.loads(json.dumps(base))
    check("before: push on goes to every push destination, email on to "
          "every email account",
          st.row_to(s, dict(enabled=True, email=True), "complete")
          == ["a", "b", "m"]
          and st.row_to(s, dict(enabled=True, email=False), "x") == ["a", "b"])
    s["rows"]["complete"]["to"] = ["b"]
    s["dest_channels"] = {"b": "farm"}
    opts = st.render_options(s, ENV)
    check("a notification goes only to its own destinations",
          len(opts["complete"].split("\n")) == 1
          and "n2.example.com/farm" in opts["complete"]
          and "complete_email" not in opts, opts.get("complete"))
    check("...with their names, line for line",
          opts["complete_names"] == "ntfy 2")
    check("...each printer's channel over the destination's own",
          "n2.example.com/farm" in opts["complete@max"])
    s2 = json.loads(json.dumps(s))
    s2["rows"]["complete"]["to"] = []
    check("none: not sent", "complete" not in st.render_options(s2, ENV))
    # The UI link's address changed: the other links using it follow
    us = st.defaults("U1")
    us["printer_url"] = "http://192.0.2.51"
    us["live_camera"] = "http://192.0.2.51:8080/webcam/?action=stream"
    us["buttons"] = {"slots": [{"kind": "ui"}, {"kind": "custom", "name":
                     "Fluidd", "url": "http://192.0.2.51:4408/"},
                     {"kind": "custom", "name": "Other",
                      "url": "http://192.0.2.9/"}], "fault": {"kind": "error"}}
    out = st.validate({"printer_url": "http://snapmaker-u1"}, us, ENV)
    check("a new UI link address: the Live Camera link and Custom URLs on "
          "the old one follow (ports kept), others left",
          out["live_camera"] == "http://snapmaker-u1:8080/webcam/?action=stream"
          and out["buttons"]["slots"][1]["url"] == "http://snapmaker-u1:4408/"
          and out["buttons"]["slots"][2]["url"] == "http://192.0.2.9/",
          (out["live_camera"], out["buttons"]))
    # The countdown (only in the file for now): 0 is none, kept within
    # 0 to 60, and a request may set it
    cs = st.defaults("U1")
    check("countdown: 3 by default, a comment in the file",
          cs["countdown"] == 3 and "# countdown: 3\n" in st.section_lines(cs))
    try:
        st.validate({"countdown": 61}, cs, ENV)
        refused = False
    except st.ConfigError:
        refused = True
    check("...0 accepted (no countdown), 61 refused",
          st.validate({"countdown": 0}, cs, ENV)["countdown"] == 0
          and refused)
    # Old shapes: "off" typed over "on" in the file; a request or backup
    # from before destinations (push on/off)
    row = dict(enabled=True, to=None)
    st._parse_row(row, "off, high, to=a+b")
    check("a row typed \"off\" with a list: off, sent nowhere",
          not row["enabled"] and row["to"] == [], row)
    cur = json.loads(json.dumps(s))
    cur["rows"]["complete"]["to"] = ["a", "b"]
    out = st.validate(dict(rows={"complete": {"enabled": False}}), cur, ENV)
    check("a request with push off and no list: off (not still sent to "
          "the old list)", st.row_to(out, out["rows"]["complete"],
                                     "complete") == [],
          out["rows"]["complete"])
    out = st.validate(dict(rows={"complete": {"enabled": False,
                                              "email": True}}), cur, ENV)
    check("...push off, email on: the email account only",
          st.row_to(out, out["rows"]["complete"], "complete") == ["m"],
          out["rows"]["complete"])
    e = problem_of(lambda: st.validate({"rows": {"complete": {"to": ["b"]}},
                     "dest_channels": {"b": ""}}, s))
    check("a topic is required where ntfy is used",
              "Topic for" in e, e)
    rows = {rid: {"to": ["a"]} for rid in st.ROW_IDS}
    rows["complete"] = {"to": ["a", "m"]}
    v = st.validate({"rows": rows,
                     "dest_channels": {"a": "u1", "b": "", "m": "c@x.com"}},
                    s)
    check("saved: on, email on, unused ntfy 2 needs no topic",
          v["rows"]["complete"]["enabled"] and v["rows"]["complete"]["email"]
          and v["rows"]["complete"]["to"] == ["a", "m"])
    check("the destinations keep their own topics (a printer's stays its "
          "own)", [d["topic"] for d in v["destinations"][:2]]
          == ["u1", "old2"])
    text = "\n".join(st.settings_lines(v)) if hasattr(st, "settings_lines") \
        else ""
    back = st.parse_section({"complete": "on, default, email, to=a+m",
                             "dest_channels": '{"a": "u1"}'}, fresh())
    check("written and read back",
          back["rows"]["complete"]["to"] == ["a", "m"]
          and back["dest_channels"] == {"a": "u1"}, (back["rows"]["complete"],
                                                    text[:0]))
    # The system notifications' own channel for a destination
    sy = json.loads(json.dumps(v))
    sy["system_channels"] = {"a": "pushraker"}
    so = st.render_options(sy, ENV)
    check("system notifications go to their own channel; every other "
          "notification (incoming ones too) to the printer's",
          "/pushraker" in so.get("pushraker_error", "")
          and "/u1" not in so.get("pushraker_error", "")
          and "/u1" in so.get("macro_default", "")
          and "/pushraker" not in so.get("macro_default", "")
          and "/u1" in so.get("started", ""),
          (so.get("pushraker_error"), so.get("macro_default")))
    e = problem_of(lambda: st.validate({"system_channels": {"a": "bad topic/x?priority=max"}}, v))
    check("a system channel is checked as a printer's is", bool(e), e)
    only = {rid: {"to": []} for rid in st.ROW_IDS}
    only["pushraker_error"] = {"to": ["b"]}
    e = problem_of(lambda: st.validate({"rows": only, "dest_channels": {"a": "u1", "b": ""},
                     "system_channels": {}}, s))
    check("used only by system notifications, no channel at all: "
              "refused", "System notifications" in e, e)
    # A system notification and the printer's own going to one, no
    # system channel set: the printer's (the page asks for theirs)
    both = {rid: {"to": []} for rid in st.ROW_IDS}
    both["pushraker_error"] = {"to": ["a"]}
    both["complete"] = {"to": ["a"]}
    # A backup's "pushraker" section: only the shapes the page reads
    own = st._backup_own({
        "history": {"keep": 27, "mb": 5, "x": "no"},
        "system": {"rows": {"pushraker_error": {"to": ["a"]}, "started": {}},
                   "channels": {"a": "t", "b": 3}},
        "address": {"address": "192.168.1.9", "port": "x"},
        "tailscale": {"site": 12, "printers": ["A", 3]},
        "plugins": {"plugins": [{"id": "happy_hare", "version": "1.2.3",
                                 "on": ["A", 5]}, "junk"],
                    "harnesses": "junk"}})
    check("backup, Pushraker's own: junk in the file dropped, the rest "
          "as the page reads it",
          own["history"] == {"keep": 27, "mb": 5}
          and list(own["system"]["rows"]) == ["pushraker_error"]
          and own["system"]["channels"] == {"a": "t"}
          and own["address"] == {"address": "192.168.1.9", "port": 0}
          and own["tailscale"] == {"site": 12, "printers": ["A"]}
          and own["plugins"]["plugins"][0]["on"] == ["A"]
          and len(own["plugins"]["plugins"]) == 1
          and own["plugins"]["harnesses"] == []
          and st._backup_own({"tailscale": "x"}) is None, own)
    check("backup: Pushraker's language is kept, a code only (the page "
          "passes over one it doesn't have)",
          st._backup_own({"language": "pt-BR"}) == {"language": "pt-BR"}
          and st._backup_own({"language": "../etc"}) is None
          and st._backup_own({"language": 5}) is None
          and st.backup_read(st.backup_file([], None, "1", "now", {
              "language": "xx"}))["pushraker"] == {"language": "xx"})
    own = st._backup_own({"plugins": {"plugins": [{
        "id": "ffmpeg", "options": {"all_cores": True, "bad": {"x": 1}}}]}})
    check("backup: a plugin's own settings kept (plain values only)",
          own["plugins"]["plugins"][0]["options"] == {"all_cores": True},
          own)
    bare = {"rows": {"complete": {"to": ["a"], "email": True,
                                  "enabled": True}},
            "custom": [{"name": "c1", "to": ["a"], "topic": "mine"}],
            "templates": {"complete": {"title": "T", "topic": "other"}},
            "dest_channels": {"a": "u1"}, "system_channels": {"a": "s"}}
    st.strip_assignments(bare)
    check("backup without destinations: no list, email flag, topic of "
          "its own or channel left anywhere",
          bare == {"rows": {"complete": {"enabled": True}},
                   "custom": [{"name": "c1"}],
                   "templates": {"complete": {"title": "T"}}}, bare)
    kept = st.validate({"rows": both,
                        "dest_channels": {"a": "u1", "b": "x"}}, s)
    check("no system channel of their own: the printer's, and the page "
          "isn't given it as theirs (a save would make it theirs)",
          "/u1" in st.render_options(kept, ENV).get("pushraker_error", "")
          and st.public_view(kept, ENV, False, "0")["system_channels"]
          == {})
    ok = st.validate({"rows": only, "dest_channels": {"a": "u1", "b": ""},
                      "system_channels": {"b": "sys"}}, s)
    oo = st.render_options(ok, ENV)
    check("...with a system channel: saved and sent there, the printer's "
          "left empty", "/sys" in oo.get("pushraker_error", ""),
          oo.get("pushraker_error"))
    pv = st.public_view(v, ENV, False, "x")
    check("the page gets each row's destinations and each channel",
          pv["rows"]["complete"]["to"] == ["a", "m"]
          and pv["rows"]["started"]["to"] == ["a"]
          and pv["dest_channels"]["m"] == "c@x.com")


def run_remote_access_tests():
    """The printer's remote access IP or hostname (General) and the Web UI
    and Live Camera buttons' own port and path; settings from before it
    converted on load."""
    print("Remote access IP or hostname")
    env = st.Env(cameras=ENV.cameras)
    v = st.validate(dict(enabled=False, remote_host="u1.home", buttons={
        "slots": [{"kind": "ui", "path": ":4408/"},
                  {"kind": "camera", "path": ":8080/stream"},
                  {"kind": "none"}], "fault": {"kind": "error"}}),
        fresh(), env)
    check("the buttons: http://<it><their port and path>",
          st.links(v, "complete", env) == [
              ("Web UI", "http://u1.home:4408/"),
              ("Live Camera", "http://u1.home:8080/stream")]
          and v["printer_url"] == "http://u1.home:4408/", st.links(
              v, "complete", env))
    w = st.validate({"remote_host": "192-0-2-51-via-72"}, v, env)
    check("...another IP or hostname: the same ports and paths",
          w["printer_url"] == "http://192-0-2-51-via-72:4408/"
          and w["live_camera"] == "http://192-0-2-51-via-72:8080/stream",
          w["printer_url"])
    for bad in ("u1.home:8080", "http://u1.home", "u1 home", "a..b", "-u1.home",
                "192.0.2.999", "u1/x"):
        try:
            st.validate({"remote_host": bad}, v, env)
            ok = False
        except st.ConfigError:
            ok = True
        check(f"...{bad!r} refused", ok)
    try:
        st.validate({"buttons": {"slots": [{"kind": "ui", "path": "x y"},
                                           {"kind": "none"}, {"kind": "none"}],
                                 "fault": {"kind": "none"}}}, v, env)
        ok = False
    except st.ConfigError:
        ok = True
    check("...a button's port and path checked", ok)
    # From before: the UI link and a typed Live Camera link
    old = fresh()
    old.update(printer_url="http://192.0.2.51:4408/",
               live_camera="http://192.0.2.51:8080/stream")
    st.migrate_remote(old)
    check("old settings: the IP from the UI link, the ports and paths on "
          "the buttons", old["remote_host"] == "192.0.2.51"
          # (the first the Web UI, the second the Live Camera; their
          # ports and paths kept once for each kind: Button/link URLs)
          and old["buttons"]["slots"][0] == {"kind": "ui"}
          and old["buttons"]["slots"][1] == {"kind": "camera"}
          and old["buttons"]["urls"] == {"ui": ":4408/",
                                         "camera": ":8080/stream"}
          and st.button_kind(old["buttons"]["slots"][0], 0) == "ui"
          and st.button_kind(old["buttons"]["fault"], "fault") == "error",
          old["buttons"])
    old = fresh()
    old.update(printer_url="bambulab://bbl/home",
               live_camera="http://10.0.0.5/cam")
    st.migrate_remote(old)
    check("...a Live Camera link on another address: a Custom URL button",
          old["buttons"]["slots"][1] == {"kind": "custom", "id": "c1"}
          and old["buttons"]["custom"] == [{
              "id": "c1", "name": "Live Camera",
              "url": "http://10.0.0.5/cam"}]
          and st.button(old, old["buttons"]["slots"][1], None, 1)
          == ("custom", "Live Camera", "http://10.0.0.5/cam")
          and not old["remote_host"] and old["live_camera"] == "",
          old["buttons"])
    h = st.validate(dict(enabled=False, remote_host="u1.example.com"),
                    dict(fresh(), printer_url="https://u1.example.com/"), env)
    check("...an https link stays https",
          h["printer_url"] == "https://u1.example.com/", h["printer_url"])
    for bad in (":99999/", ":0/"):
        try:
            st.validate({"buttons": {"slots": [{"kind": "camera",
                                                "path": bad},
                                               {"kind": "none"},
                                               {"kind": "none"}],
                                     "fault": {"kind": "none"}}}, v, env)
            ok = False
        except st.ConfigError:
            ok = True
        check(f"...a button port {bad} refused", ok)
    try:
        st.validate({"buttons": {"slots": [{"kind": "custom", "name": "X",
                                            "url": "http://u1:70000/"},
                                           {"kind": "none"}, {"kind": "none"}],
                                 "fault": {"kind": "none"}}}, v, env)
        ok = False
    except st.ConfigError:
        ok = True
    check("...a Custom URL's port over 65535 refused", ok)
    app = st.Env(app_urls=({"menu": "Bambu Handy", "button": "Handy app",
                            "url": "bambulab://bbl/home", "default": True},))
    b = st.validate(dict(enabled=False, printer_url="bambulab://bbl/home",
                         live_camera="bridge", remote_host="10.0.0.9"),
                    fresh(), app)
    check("...the maker's app and Pushraker's live view stay",
          b["printer_url"] == "bambulab://bbl/home"
          and b["live_camera"] == "bridge", b["printer_url"])


def run_progress_values_tests():
    print("Progress percentages")
    v = st.validate({"progress_values": "10, 60,90"}, fresh())
    check("three percentages kept", v["progress_values"] == "10,60,90"
          and st.progress_values(v) == {25: 10, 50: 60, 75: 90})
    for bad in ("10,60", "0,50,75", "10,50,100", "a,50,75"):
        try:
            st.validate({"progress_values": bad}, fresh())
            ok = False
        except st.ConfigError:
            ok = True
        check(f"...{bad!r} refused", ok)
    check("Prints over: 30 minutes by default, for the component too",
          st.validate({}, fresh())["progress_over"] == 30)
    for good in (0, "45", 9999):
        check(f"...{good!r} kept", st.validate(
            {"progress_over": good}, fresh())["progress_over"] == int(good))
    for bad in ("", "a", -1, 10000, None):
        try:
            st.validate({"progress_over": bad}, fresh())
            field = ""
        except st.ConfigError as e:
            field = e.field
        check(f"...{bad!r} refused, at its field", field == "progress_over",
              field)
    check("...old settings: 25, 50, 75", st.progress_values(fresh())
          == {25: 25, 50: 50, 75: 75})


def run_review2_tests():
    here = {"destinations": [{"id": "d1"}, {"id": "d2"}], "rows": {},
            "custom": [{"name": "A", "to": ["d2"], "enabled": True}]}
    src = {"rows": {}, "custom": [
        {"name": "A", "to": ["x"], "enabled": True},
        {"name": "New on", "enabled": True},
        {"name": "New off", "enabled": False, "to": []}]}
    st.keep_assignments(src, here)
    check("keep_assignments: a custom notification here keeps its "
          "destinations; a new one that is on goes everywhere, one that "
          "is off nowhere",
          [c.get("to") for c in src["custom"]]
          == [["d2"], ["d1", "d2"], []], src["custom"])
    fresh = st.defaults("P", set())
    s = dict(fresh, name="X", dest_channels={"d1": "t"},
             system_channels={"d1": "s"})
    out, _, keys = st.reset(dict(s), fresh, ["general"])
    check("reset General: the name goes back, each destination's topic "
          "or recipients for this printer stay (with the destinations)",
          out["name"] == "P" and out["dest_channels"] == {"d1": "t"}
          and out["system_channels"] == {"d1": "s"}, out["dest_channels"])
    out, _, keys = st.reset(dict(s), fresh, ["all"])
    check("reset Everything: they go too", out["dest_channels"] == {},
          out["dest_channels"])
    # A destination under another name is never matched by its id (its
    # token would go to another's messages)
    here = [{"id": "d1", "type": "telegram", "name": "Family bot"}]
    check("dest_map: same id and kind, another name: no match",
          st.dest_map([{"id": "d1", "type": "telegram",
                        "name": "Work bot"}], here) == {}
          and st.dest_map([{"id": "d7", "type": "telegram",
                            "name": "family BOT"}], here) == {"d7": "d1"})
    new, ids = st.restore_destinations(
        [{"id": "d1", "type": "telegram", "name": "Work bot"}], here)
    check("restore_destinations: ...and it comes as a new destination, "
          "the one here kept",
          ids["d1"] != "d1" and [d["name"] for d in new]
          == ["Family bot", "Work bot"] and new[1]["id"] == ids["d1"],
          (new, ids))
    # A restore adds and overwrites destinations, it never deletes
    here2 = [{"id": "d1", "type": "email", "name": "Email",
              "email_host": "h"},
             {"id": "d2", "type": "ntfy", "name": "ntfy"}]
    new, ids = st.restore_destinations(
        [{"id": "d1", "type": "email", "name": "Email 2",
          "email_host": "x"},
         {"id": "d5", "type": "ntfy", "name": "NTFY",
          "server": "https://n.example"}], here2)
    check("restore_destinations: one here the backup doesn't have stays; "
          "the same name is overwritten in place; a new one is added",
          [(d["id"], d["name"]) for d in new]
          == [("d1", "Email"), ("d2", "NTFY"), (ids["d1"], "Email 2")]
          and ids["d5"] == "d2" and ids["d1"] not in ("d1", "d2")
          and new[1].get("server") == "https://n.example", (new, ids))
    check_certificate_box()
    # 0.5.0b3's "Other (Apprise address)": the rest is restored without it
    old = {"id": "d3", "type": "apprise", "name": "Zulip"}
    new, ids = st.restore_destinations(
        [old, {"id": "d5", "type": "ntfy", "name": "ntfy"}], here2)
    check("restore_destinations: a type there is no more is left out",
          ids == {"d5": "d2"} and [d["type"] for d in new]
          == ["email", "ntfy"], (new, ids))
    with tempfile.TemporaryDirectory() as tmp:
        store = st.Store(tmp, tmp, "U1")
        s = st.validate(dict(enabled=True, dest_channels={"d1": "topic_1"},
                             destinations=[dict(
                                 id="d1", type="ntfy", name="Phone",
                                 server="https://n.example")]),
                        st.defaults("U1"))
        store.save(s)
        with open(store.settings_path, "a", encoding="utf-8") as f:
            f.write("\n[pushraker destination d3]\ntype: apprise\n"
                    "name: Zulip\n")
        for again in ("loaded", "saved and loaded again"):
            got = st.Store(tmp, tmp, "U1").load()
            check(f"a settings file with one, {again}: the others are sent "
                  "to", [d["id"] for d in got["destinations"]] == ["d1"]
                  and len(st.push_views(got)) == 1, got["destinations"])
            st.Store(tmp, tmp, "U1").save(got)
    # A notification this printer doesn't have uses no destination
    import copy
    base = st.validate(dict(enabled=True, provider="ntfy",
                            server="https://ntfy.example.com", topic="u1"),
                       st.defaults("U1"), st.Env())
    did = base["destinations"][0]["id"]

    def missing(env, row):
        data = copy.deepcopy(base)
        data["dest_channels"] = {}
        for r in data["rows"].values():
            r["to"] = []
        data["rows"][row]["to"] = [did]
        data["destinations"] = [dict(x, topic="")
                                for x in data["destinations"]]
        return problem_of(lambda: st.validate(data, base, env))
    check("a topic is asked for a notification this printer has",
          "Topic for U1 is missing" in missing(st.Env(), "complete")
          and "Topic for U1 is missing" in missing(st.Env(),
                                                   "chamber_fault"))
    check("...not for one it doesn't have (the page doesn't show it)",
          "is missing" not in missing(
              st.Env(rows_missing=["chamber_fault"]), "chamber_fault"),
          missing(st.Env(rows_missing=["chamber_fault"]), "chamber_fault"))


def run_button_tests():
    print("Buttons/links")
    env = st.Env(cameras=ENV.cameras,
                 error_index_url="https://wiki.example.com/errors")
    base = dict(provider="ntfy",
                server="https://ntfy.example.com", topic="u1",
                printer_url="http://192.168.1.5/",
                live_camera="http://192.168.1.5:8080/")
    ui = ("Web UI", "http://192.168.1.5/")
    cam = ("Live Camera", "http://192.168.1.5:8080/")
    err = ("Error page", "https://wiki.example.com/errors")
    sp = ("Spoolman", "http://192.168.1.20:7912/")
    v = st.validate(dict(base, enabled=True), fresh(), env)
    check("default: Web UI, Live Camera; the error page after them on faults",
          st.links(v, "complete", env) == [ui, cam]
          and st.links(v, "error", env) == [ui, cam, err],
          st.links(v, "error", env))
    custom = {"kind": "custom", "name": "Spoolman",
              "url": "http://192.168.1.20:7912/"}

    def with_slots(*slots):
        return st.validate(dict(base, enabled=True, buttons={
            "slots": list(slots), "fault": {"kind": "error"}}), fresh(), env)
    none = {"kind": "none"}
    v = with_slots({"kind": "camera"}, none, custom)
    check("slots in their order, None left out",
          st.links(v, "complete", env) == [cam, sp])
    check("the fault button: after one", st.links(with_slots(
        {"kind": "ui"}, none, none), "error", env) == [ui, err])
    check("...as the first with none", st.links(with_slots(
        none, none, none), "error", env) == [err])
    check("...in place of the third with three",
          st.links(with_slots({"kind": "ui"}, {"kind": "camera"}, custom),
                   "error", env) == [ui, cam, err])
    o = st.render_options(st.validate(dict(
        base, enabled=True, buttons={"slots": [{"kind": "ui"}, none, custom],
                                     "fault": {"kind": "error"}},
        rows={"complete": {"enabled": True}, "error": {"enabled": True}}),
        fresh(), env), env)
    check("...in ntfy's actions", "Spoolman" in o.get("complete", "")
          and "Error%20page" in o.get("error", ""), o.get("complete"))
    check("no error page where the printer has none",
          st.links(v, "error", st.Env(cameras=ENV.cameras)) == [cam, sp])
    smv = with_slots({"kind": "spoolman"}, none, none)
    senv = st.Env(cameras=ENV.cameras, spoolman_url="http://localhost:7912")
    check("Spoolman: its page, on the printer's address when Moonraker has "
          "it on the printer itself", st.links(smv, "complete", senv)
          == [("Spoolman", "http://192.168.1.5:7912/")],
          st.links(smv, "complete", senv))
    check("...on another computer, as set", st.links(smv, "complete", st.Env(
        cameras=ENV.cameras, spoolman_url="http://192.168.1.20:7912"))
        == [sp])
    check("...no Spoolman set: no button", st.links(smv, "complete", env)
          == [])
    e = with_slots({"kind": "custom", "name": "", "url": ""}, none, none)
    check("an empty Custom URL is no button",
          e["buttons"]["slots"][0] == none)
    back = st.parse_section({"buttons": json.dumps(v["buttons"])}, fresh())
    check("written and read back", back["buttons"] == v["buttons"]
          and any(line.startswith("buttons: ")
                  for line in st.section_lines(v)), back["buttons"])
    old = st.parse_section({"printer_url": "", "enabled": "true"}, fresh())
    never = st.parse_section({"printer_url": ""}, fresh())
    check("...one that was never set up has them: nobody emptied it",
          never["buttons"] == fresh()["buttons"], never["buttons"])
    check("from before: an empty UI link had no Web UI or camera buttons",
          old["buttons"]["slots"] == [none] * 3
          and old["buttons"]["fault"] == {"kind": "error"})
    check("...one that was set keeps the defaults", st.parse_section(
        {"printer_url": "http://u1/"}, fresh())["buttons"]
        == st.DEFAULT_BUTTONS)
    bambu = st.Env(app_urls=[{"menu": "Bambu Handy", "button": "Handy app",
                              "url": "bambulab://bbl/home", "default": True}])
    hv = st.validate(dict(base, enabled=True, printer_url="http://10.0.0.5/",
                          live_camera=""), fresh(), bambu)
    check("Bambu: the UI button is always the Handy app",
          st.links(hv, "complete", bambu)[0] == (
              "Handy app", "bambulab://bbl/home"),
          st.links(hv, "complete", bambu))
    check("the component isn't sent them without links in the text",
          "buttons" not in st.render_options(v, env))
    good = [{"kind": "ui"}, none, none]
    for raw, what in (
            ({"slots": [{"kind": "x"}] * 3}, "an unknown kind"),
            ({"slots": [{"kind": "ui"}] * 2}, "two slots"),
            ({"slots": [{"kind": "custom", "name": "A, B",
                         "url": "http://x/"}] + good[1:]},
             "a comma in a name"),
            ({"slots": [{"kind": "custom", "name": "A", "url": ""}]
              + good[1:]}, "a name without an address"),
            ({"slots": [{"kind": "custom", "name": "A",
                         "url": "javascript:alert(1)"}] + good[1:]},
             "a script address")):
        bad(dict(base, buttons=raw), "rejects " + what)


def run_locked_rows_tests():
    """pushraker errors: its text can't be edited; an edit is dropped."""
    s = st.defaults("U1")
    s["templates"] = {"pushraker_error": {"title": "x", "contents": "y"}}
    d = st.template_default("pushraker_error")
    check("pushraker errors: a saved edit is ignored",
          st.template(s, "pushraker_error") == d)
    check("...and dropped when the templates are cleaned",
          "pushraker_error" not in st.clean_templates(s["templates"]))
    s["templates"] = {"pushraker_error": {"title": "x", "limit": 10}}
    check("...but its limit (and the rest that isn't its text) is the "
          "user's: kept, the text still the default's",
          st.template(s, "pushraker_error")["limit"] == 10
          and st.template(s, "pushraker_error")["title"] == d["title"]
          and st.clean_templates(s["templates"]).get("pushraker_error")
          == {"limit": 10},
          st.clean_templates(s["templates"]))
    groups = dict((r[0], r[6]) for r in st.ROWS)
    check("...on by default, push and email, in Pushraker",
          s["rows"]["pushraker_error"]["enabled"]
          and s["rows"]["pushraker_error"]["email"]
          and groups["pushraker_error"] == "pushraker")
    order = []
    for r in st.ROWS:
        g = "filaments" if r[6] in ("filament", "spoolman", "refill") \
            else r[6]
        if g not in order:
            order.append(g)
    check("categories in order: Print, Filaments, Printer, Dryer, Chamber "
          "temperature, Faults, Pushraker", order == [
              "print", "filaments", "printer", "dryer", "chamber", "fault",
              "pushraker"], order)
    check("Pushraker holds its errors, its updates, new hardware, "
          "diagnostics ready and incoming notifications; Software updates "
          "is under Printer",
          [k for k, g in groups.items() if g == "pushraker"]
          == ["pushraker_error", "pushraker_update", "pushraker_hardware",
              "pushraker_diagnostics", "macro"]
          and groups["updates"] == "printer", groups)
    check("Connection lost / restored is in Faults now",
          dict((r[0], r[6]) for r in st.ROWS)["reconnected"] == "fault")


def run_odd_file_tests():
    """A pushraker.conf with something odd in it (edited by hand, on
    Windows, by another program) still loads: read as empty, it was a new
    install's settings, and the next save wrote those over the real
    ones."""
    print("A settings file with something odd in it")
    base = "[pushraker]\nenabled: true\nname: Mine\n"
    odd = {
        "a byte-order mark (a Windows editor)":
            ("\ufeff" + base).encode("utf-8"),
        "a byte that isn't UTF-8":
            base.encode() + b"printer_url: http://caf\xe9.local\n",
        "a line before [pushraker]": ("oops\n" + base).encode(),
        "a line that isn't a setting": (base + "oops\nlayers_complete: 3\n")
            .encode(),
        "a template over the size limit":
            (base + "started_contents: " + "x" * 6000 + "\n").encode(),
        "a title over the size limit":
            (base + "started_title: " + "x" * 1500 + "\n").encode(),
        "a template's camera that can't be one":
            (base + "started_camera: " + "c" * 80 + "\n").encode(),
    }
    for what, data in odd.items():
        work = tempfile.mkdtemp()
        store = st.Store(os.path.join(work, "config"), work, name="New")
        os.makedirs(os.path.dirname(store.settings_path), exist_ok=True)
        with open(store.settings_path, "wb") as f:
            f.write(data)
        try:
            s = store.load()
            got = (s["name"], s["enabled"])
        except Exception as e:
            got = repr(e)
        check(f"{what}: the rest still loads", got == ("Mine", True), got)
        shutil.rmtree(work, ignore_errors=True)


def run_plugin_link_tests():
    print("Plugin web page links")
    env = st.Env(cameras=ENV.cameras)
    env.mmu_ui = [{"name": "Box", "port": 8291, "path": "/",
                   "plugin": "happy_hare"}]
    v = st.validate(dict(enabled=False, remote_host="u1.home"), fresh(), env)
    got = st.plugin_link(v, env, "happy_hare")
    check("default: its own port at General's address",
          got == {"default": "http://u1.home:8291/", "name": "MMU",
                  "typed": ""}, got)
    check("...and button 3's MMU link is it",
          st.mmu_link(v, env) == ("http://u1.home:8291/", "MMU"))
    check("a plugin without a web page: none",
          st.plugin_link(v, env, "spoolman") == {})
    w = st.validate({"plugin_links": {"happy_hare": "http://10.0.0.40/box"}},
                    v, env)
    check("typed: used as typed", st.mmu_link(w, env)
          == ("http://10.0.0.40/box", "MMU")
          and st.plugin_link(w, env, "happy_hare")["typed"]
          == "http://10.0.0.40/box")
    check("...the default still given",
          st.plugin_link(w, env, "happy_hare")["default"] == "http://u1.home:8291/")
    x = st.validate({"remote_host": "100.64.0.9"}, w, env)
    check("a page save without them keeps them",
          x["plugin_links"] == {"happy_hare": "http://10.0.0.40/box"}
          and st.plugin_link(x, env, "happy_hare")["default"]
          == "http://100.64.0.9:8291/")
    for bad in ("javascript:alert(1)", "u1.home:8291", "ftp://x/"):
        try:
            st.validate({"plugin_links": {"happy_hare": bad}}, v, env)
            ok = False
        except st.ConfigError:
            ok = True
        check(f"refused: {bad}", ok)
    sec = dict(line.split(": ", 1) for line in st.section_lines(w)
               if ": " in line and not line.startswith("#"))
    rt = st.parse_section(sec, st.defaults("U1"))
    check("kept in the settings file", rt.get("plugin_links")
          == {"happy_hare": "http://10.0.0.40/box"}, rt.get("plugin_links"))
    check("none: no line", not any(line.startswith("plugin_links")
                                   for line in st.section_lines(v)))


def run_button_url_tests():
    print("Button/link URLs and custom buttons")
    env = st.Env(cameras=ENV.cameras, spoolman_url="http://localhost:7912",
                 bridge_url="http://192.168.1.20:4665/p/u1/live")
    env.mmu_ui = [{"name": "Box", "port": 8291, "path": "/",
                   "plugin": "happy_hare"}]
    base = dict(enabled=False, remote_host="u1.home",
                printer_url="http://u1.home/")
    # Saved before Button/link URLs: paths on the buttons, Custom URL
    # buttons with their own name and address
    old = {"slots": [{"kind": "ui", "path": ":4408/"},
                     {"kind": "auto", "path": "/webcam/webrtc"},
                     {"kind": "custom", "name": "Bed", "url": "http://b/"}],
           "fault": {"kind": "custom", "name": "Bed", "url": "http://b/"}}
    v = st.validate(dict(base, buttons=old), fresh(), env)
    bt = v["buttons"]
    check("old buttons: each kind's port and path kept once, a Custom URL "
          "button one of the user's own, both places the same one",
          bt["urls"] == {"ui": ":4408/", "camera": "/webcam/webrtc"}
          and bt["custom"] == [{"id": "c1", "name": "Bed",
                                "url": "http://b/"}]
          and bt["slots"][2] == bt["fault"] == {"kind": "custom",
                                                "id": "c1"}, bt)
    check("...and every button opens what it did",
          st.links(v, "complete", env) == [
              ("Web UI", "http://u1.home:4408/"),
              ("Live Camera", "http://u1.home/webcam/webrtc"),
              ("Bed", "http://b/")]
          and v["printer_url"] == "http://u1.home:4408/"
          and v["live_camera"] == "http://u1.home/webcam/webrtc",
          st.links(v, "complete", env))
    check("...saving again changes nothing",
          st.clean_buttons(bt) == bt)
    au = st.clean_buttons({"slots": [{"kind": "auto"}] * 3,
                           "fault": {"kind": "auto"}})
    check("Automatic is the third button's: saved in another place from "
          "before, it is what it stood for there (Web UI, Live Camera, "
          "the error page)",
          au == {"slots": [{"kind": "ui"}, {"kind": "camera"},
                           {"kind": "auto"}], "fault": {"kind": "error"}}
          and st.DEFAULT_BUTTONS == au, au)
    # The Live Camera as a Custom URL in place of the camera bridge
    w = st.validate(dict(base, live_camera="bridge", buttons={
        "slots": [{"kind": "auto"}] * 3,
        "urls": {"camera": "http://10.0.0.60:8080/stream"}}), fresh(), env)
    check("a Custom URL for the Live Camera: that address, not the bridge",
          w["live_camera"] == "http://10.0.0.60:8080/stream"
          and st.links(w, "complete", env)[1]
          == ("Live Camera", "http://10.0.0.60:8080/stream")
          and st.bridge_in_use(dict(w))["live_camera"]
          == "http://10.0.0.60:8080/stream", st.links(w, "complete", env))
    k = st.validate(dict(base, buttons={"slots": [{"kind": "auto"}] * 3}),
                    w, env)
    check("places sent without the addresses (an older page, a script): "
          "the addresses saved are kept",
          k["buttons"]["urls"] == w["buttons"]["urls"]
          and k["live_camera"] == "http://10.0.0.60:8080/stream",
          k["buttons"])
    b = st.validate(dict(base, live_camera="bridge", buttons={
        "slots": [{"kind": "auto"}] * 3, "urls": {}, "custom": []}), w, env)
    check("back to the bridge: its button is still named Live Camera",
          b["live_camera"] == "bridge"
          and st.links(b, "complete", env)[1]
          == ("Live Camera", "http://192.168.1.20:4665/p/u1/live"),
          st.links(b, "complete", env))
    items = st.button_items(b, "complete", env)
    check("Automatic on the third button: Spoolman, though the printer has "
          "an MMU with a web panel too",
          [k for k, _, _ in items] == ["ui", "camera", "spoolman"], items)
    m = st.validate({"buttons": {"slots": [{"kind": "ui"}, {"kind": "camera"},
                                           {"kind": "mmu"}]}}, b, env)
    items = st.button_items(m, "complete", env)
    check("...the MMU's panel chosen by name: its button, named MMU",
          items[2] == ("mmu", "MMU", "http://u1.home:8291/"), items)
    hook = hook_url(dict(m, webhook_url="https://example.com/h"),
                    "complete", env)
    check("...a webhook's fields named as before: live_camera, and the "
          "MMU's panel by the unit's own name",
          ":live_camera=" in hook and ":box=" in hook
          and ":mmu=" not in hook, hook)
    # Spoolman's address typed
    check("Spoolman: Moonraker's, at the printer's address",
          st.spoolman_link(b, env) == "http://u1.home:7912/",
          st.spoolman_link(b, env))
    sp = st.validate({"buttons": {"slots": [{"kind": "spoolman"}] * 3, "urls": {
        "spoolman": "http://100.64.0.7:7912/"}}}, b, env)
    check("...typed in Button/link URLs: as typed",
          st.spoolman_link(sp, env) == "http://100.64.0.7:7912/"
          and st.links(sp, "complete", env)[0]
          == ("Spoolman", "http://100.64.0.7:7912/"))
    # The user's own buttons
    cu = st.validate({"buttons": {
        "slots": [{"kind": "custom", "id": "c2"}, {"kind": "none"},
                  {"kind": "custom", "id": "c9"}],
        "fault": {"kind": "none"},
        "custom": [{"id": "c1", "name": "", "url": ""},
                   {"id": "c2", "name": "Bed camera",
                    "url": "http://u1.home:8081/bed"}]}}, b, env)
    check("a custom button: chosen by its id; one left empty dropped; a "
          "place whose button is gone shows nothing",
          cu["buttons"]["custom"] == [{"id": "c2", "name": "Bed camera",
                                       "url": "http://u1.home:8081/bed"}]
          and cu["buttons"]["slots"][2] == {"kind": "none"}
          and st.links(cu, "complete", env)
          == [("Bed camera", "http://u1.home:8081/bed")], cu["buttons"])
    mv = st.validate({"remote_host": "100.64.0.9"}, cu, env)
    check("the remote access IP or hostname changed: a custom button on "
          "the old one follows",
          mv["buttons"]["custom"][0]["url"] == "http://100.64.0.9:8081/bed",
          mv["buttons"])
    sec = dict(line.split(": ", 1) for line in st.section_lines(cu)
               if ": " in line and not line.startswith("#"))
    rt = st.parse_section(sec, st.defaults("U1"))
    check("kept in the settings file", rt["buttons"] == cu["buttons"],
          rt["buttons"])

    def refused(buttons):
        try:
            st.validate({"buttons": buttons}, b, env)
            return False
        except st.ConfigError:
            return True
    three = [{"kind": "none"}] * 3
    check("refused: a fifth custom button, a name with a comma, an "
          "address that isn't one, the same id twice",
          refused({"slots": three, "custom": [
              {"id": f"c{n}", "name": "A", "url": "http://a/"}
              for n in range(1, 6)]})
          and refused({"slots": three, "custom": [
              {"id": "c1", "name": "a,b", "url": "http://a/"}]})
          and refused({"slots": three, "custom": [
              {"id": "c1", "name": "A", "url": "javascript:alert(1)"}]})
          and refused({"slots": three, "custom": [
              {"id": "c1", "name": "A", "url": "http://a/"},
              {"id": "c1", "name": "B", "url": "http://b/"}]}))
    check("refused: a whole address for the Web UI, a path for Spoolman, "
          "a port out of range, a script as the Live Camera",
          refused({"slots": three, "urls": {"ui": "http://x/"}})
          and refused({"slots": three, "urls": {"spoolman": "/x"}})
          and refused({"slots": three, "urls": {"camera": ":70000/"}})
          and refused({"slots": three,
                       "urls": {"camera": "javascript:alert(1)//://"}}))


def run_address_login_tests():
    print("A login typed into a server's address isn't kept")
    f = st.address_without_login
    check("https://me:secret@host: the login goes",
          f("https://me:secret@ntfy.example.com/x")
          == "https://ntfy.example.com/x")
    check("a password with @ in it too",
          f("https://me:se@cret@ntfy.example.com") == "https://ntfy.example.com")
    check("a password with / in it can't be told from a path: nothing "
          "kept", f("https://me:pa/ss@ntfy.example.com") == "")
    check("an @ in the address's own path or query stays",
          f("https://ntfy.example.com:8080/a@b") == "https://ntfy.example.com:8080/a@b"
          and f("https://host/?a=b@c") == "https://host/?a=b@c")
    w = st.when_error
    check("a condition that ends too soon: said so; one with a bracket "
          "too many keeps the engine's own words",
          "isn't finished" in w("line 1: unexpected ')'", "a >")
          and w("line 1: unexpected ')'", "a) > 3") == "line 1: unexpected ')'")
    check("an address without a login: as typed",
          f("https://ntfy.example.com:8080/a") == "https://ntfy.example.com:8080/a")


def run_review_23dec_tests():
    """What the 23 Dec reviews found in settings."""
    print("23 Dec review: addresses, partial saves, resets")
    f = st.address_without_login
    check("a login whose password has a / and digits (me:2024/x@host) "
          "isn't read as host:port: nothing kept",
          f("https://me:2024/x@ntfy.example.com") == "", 
          f("https://me:2024/x@ntfy.example.com"))
    check("a login taken off and another @ left (me:p@ss/word@host): "
          "nothing kept", f("https://me:p@ss/word@ntfy.example.com") == "",
          f("https://me:p@ss/word@ntfy.example.com"))
    check("a name with a port and an @ in its path stays; so an IPv6 one",
          f("http://ntfy.home.lan:8080/a@b") == "http://ntfy.home.lan:8080/a@b"
          and f("http://[fd00::2]:8080/a@b") == "http://[fd00::2]:8080/a@b")
    env = st.Env(cameras=ENV.cameras, spoolman_url="http://localhost:7912",
                 bridge_url="http://192.168.1.20:4665/p/u1/live")
    base = dict(enabled=False, remote_host="u1.home",
                printer_url="http://u1.home/")
    full = {"slots": [{"kind": "ui"}, {"kind": "camera"},
                      {"kind": "custom", "id": "c1"}],
            "fault": {"kind": "error"},
            "urls": {"ui": ":4408/", "spoolman": "http://u1.home:7913/",
                     "camera": "http://u1.home:8080/cam"},
            "custom": [{"id": "c1", "name": "Bed",
                        "url": "http://u1.home:9000/"}]}
    v = st.validate(dict(base, buttons=full,
                         plugin_links={"happy_hare": "http://u1.home:8291/x"}),
                    fresh(), env)
    p = st.validate({"buttons": {"slots": [{"kind": "ui"}, {"kind": "none"},
                                           {"kind": "custom", "id": "c1"}],
                                 "fault": {"kind": "error"}}}, v, env)
    check("a save of the places alone keeps the addresses and the custom "
          "buttons (the third button still its custom one)",
          p["buttons"]["urls"] == v["buttons"]["urls"]
          and p["buttons"]["custom"] == v["buttons"]["custom"]
          and p["buttons"]["slots"][2] == {"kind": "custom", "id": "c1"},
          p["buttons"])
    e = st.validate({"buttons": dict(p["buttons"], urls={}, custom=[])},
                    v, env)
    check("...sent empty, they are deleted (its place then None)",
          not e["buttons"].get("urls") and not e["buttons"].get("custom")
          and e["buttons"]["slots"][2] == {"kind": "none"}, e["buttons"])
    m = st.validate({"remote_host": "u1.tail.ts.net"}, v, env)
    check("a new remote access name: every address that used the old one "
          "follows (Spoolman's, the Live Camera's Custom URL, the MMU's, a "
          "custom button's)",
          m["buttons"]["urls"]["spoolman"] == "http://u1.tail.ts.net:7913/"
          and m["buttons"]["urls"]["camera"] == "http://u1.tail.ts.net:8080/cam"
          and m["live_camera"] == "http://u1.tail.ts.net:8080/cam"
          and m["plugin_links"] == {"happy_hare": "http://u1.tail.ts.net:8291/x"}
          and m["buttons"]["custom"][0]["url"] == "http://u1.tail.ts.net:9000/",
          (m["buttons"], m["live_camera"], m["plugin_links"]))
    o = st.validate(dict(base, buttons=dict(full, urls={
        "spoolman": "http://spool.lan:7912/"})), fresh(), env)
    o = st.validate({"remote_host": "u1.tail.ts.net"}, o, env)
    check("...one somewhere else is left as it is",
          o["buttons"]["urls"]["spoolman"] == "http://spool.lan:7912/",
          o["buttons"]["urls"])
    r = st.reset(v, fresh(), ["buttons"])[0]
    r = st.validate(st.whole_buttons(r), v, env)
    check("Reset on Buttons/links, then saved as a Reset is: the typed "
          "addresses, the custom buttons and the MMU's typed address "
          "gone", not r.get("plugin_links")
          and not r["buttons"].get("custom")
          and not r["buttons"].get("urls"),
          (r.get("plugin_links"), r["buttons"]))
    old = st.validate(st.whole_buttons({"buttons": {
        "slots": [{"kind": "ui", "path": ":7125/"}, {"kind": "none"},
                  {"kind": "custom", "name": "Old", "url": "http://o/"}],
        "fault": {"kind": "none"}}}), v, env)
    check("a backup's buttons as they were saved before Button/link "
          "URLs: their own port and path and their own button, not the "
          "saved ones", old["buttons"].get("urls") == {"ui": ":7125/"}
          and [c["name"] for c in old["buttons"]["custom"]] == ["Old"],
          old["buttons"])
    part = st.validate({"buttons": {
        "slots": [{"kind": "custom", "id": "c1"},
                  {"kind": "camera", "path": ":8081/"}, {"kind": "none"}],
        "fault": {"kind": "none"}}}, v, env)
    check("a button sent with a port and path of its own, the rest not "
          "mentioned: its kind's address is the button's, the other "
          "addresses and the custom buttons stay",
          part["buttons"]["urls"] == dict(v["buttons"]["urls"],
                                          camera=":8081/")
          and part["buttons"]["custom"] == v["buttons"]["custom"]
          and part["buttons"]["slots"][0] == {"kind": "custom", "id": "c1"},
          part["buttons"])
    edge = lambda slots, fault=None: st.validate({"buttons": {  # noqa: E731
        "slots": slots, "fault": fault or {"kind": "none"}}}, v, env)
    none3 = [{"kind": "none"}] * 3
    fp = edge(none3, {"kind": "ui", "path": ":5000/"})
    bl = edge([{"kind": "camera", "path": "  "}, {"kind": "none"},
               {"kind": "none"}])
    sp = edge([{"kind": "spoolman", "path": "x"}, {"kind": "none"},
               {"kind": "none"}])
    check("...the fault button's own port and path counts too; a blank "
          "one, or one on a button it means nothing for, removes nothing",
          fp["buttons"]["urls"]["ui"] == ":5000/"
          and bl["buttons"]["urls"] == v["buttons"]["urls"]
          and sp["buttons"]["urls"] == v["buttons"]["urls"],
          (fp["buttons"]["urls"], bl["buttons"]["urls"],
           sp["buttons"]["urls"]))
    try:
        edge([{"kind": ["x"], "path": ":1/"}, {"kind": "none"},
              {"kind": "none"}])
        said = "accepted"
    except st.ConfigError:
        said = "refused"
    except Exception as e:      # noqa: BLE001
        said = type(e).__name__
    check("...a kind that isn't a word: refused or ignored as any bad "
          "button is, never an error of pushraker's own",
          said in ("refused", "accepted"), said)
    for bad in (5, True, "x", {"a": 1}):
        try:
            st.validate({"buttons": {"slots": bad}}, v, env)
            said = "accepted"
        except st.ConfigError as e:
            said = str(e)
        except Exception as e:      # noqa: BLE001
            said = type(e).__name__
        check(f"buttons whose places are {bad!r}: refused as an invalid "
              "request, not an error of pushraker's own",
              said == "Invalid request", said)
    # A backup's addresses are the ones meant: restored with another
    # remote access name, none is moved to it
    bk = st.whole_buttons({"remote_host": "u1.tail.ts.net",
                           "buttons": json.loads(json.dumps(v["buttons"])),
                           "plugin_links": dict(v["plugin_links"])})
    rs = st.validate(bk, v, env)
    check("restored with another remote access name: the backup's "
          "addresses as the file has them (they were moved to the name)",
          rs["remote_host"] == "u1.tail.ts.net"
          and rs["buttons"]["urls"] == v["buttons"]["urls"]
          and rs["buttons"]["custom"] == v["buttons"]["custom"]
          and rs["plugin_links"] == v["plugin_links"]
          and "_whole" not in rs, (rs["buttons"], rs["plugin_links"]))
    ty = st.validate({
        "remote_host": "u1.tail.ts.net",
        "plugin_links": {"happy_hare": "http://u1.home:8300/"},
        "buttons": dict(v["buttons"], custom=[
            {"id": "c1", "name": "Bed", "url": "http://u1.home:9001/"}],
            urls=dict(v["buttons"]["urls"],
                      camera="http://u1.home:8082/cam"))}, v, env)
    check("...and in a save: a custom button's, the MMU's and the Live "
          "Camera's address typed at the old name in that save are left "
          "as typed",
          ty["buttons"]["custom"][0]["url"] == "http://u1.home:9001/"
          and ty["plugin_links"] == {"happy_hare": "http://u1.home:8300/"}
          and ty["buttons"]["urls"]["camera"] == "http://u1.home:8082/cam"
          and ty["live_camera"] == "http://u1.home:8082/cam"
          and ty["buttons"]["urls"]["spoolman"]
          == "http://u1.tail.ts.net:7913/",
          (ty["buttons"], ty["plugin_links"], ty["live_camera"]))
    t = st.validate({"remote_host": "u1.tail.ts.net", "buttons": dict(
        v["buttons"], urls=dict(v["buttons"]["urls"],
                                spoolman="http://u1.home:7999/"))}, v, env)
    check("a new remote access name and, in the same save, an address "
          "typed at the old one: left as typed (the rest follow)",
          t["buttons"]["urls"]["spoolman"] == "http://u1.home:7999/"
          and t["buttons"]["urls"]["camera"]
          == "http://u1.tail.ts.net:8080/cam", t["buttons"]["urls"])
    # A printer with no remote access IP or hostname: the Live Camera's
    # Custom URL isn't taken for a link from before and made a button
    n = st.validate({"enabled": False, "buttons": {
        "slots": [{"kind": "ui"}, {"kind": "camera"}, {"kind": "auto"}],
        "fault": {"kind": "error"},
        "urls": {"camera": "http://10.0.0.60:8080/stream"}}}, fresh(), env)
    n2 = json.loads(json.dumps(n))
    st.migrate_remote(n2)
    check("no remote access name, a Custom URL for the Live Camera: "
          "loading it again changes nothing (once it became a custom "
          "button named Live Camera)",
          n2["buttons"] == n["buttons"]
          and n2["live_camera"] == n["live_camera"]
          == "http://10.0.0.60:8080/stream", (n2["buttons"],
                                              n2["live_camera"]))
    # A camera that only sends RTSP
    for cam, want in (
            ({"stream": "rtsp://u:p@10.0.0.9/live", "snapshot": ""}, True),
            ({"stream": "", "snapshot": "rtsps://10.0.0.9/live"}, True),
            ({"stream": "/webcam/stream", "snapshot": "rtsp://10.0.0.9/l"},
             False),
            ({"stream": "/webcam/stream", "snapshot": "/webcam/snap"},
             False)):
        e2 = st.Env(cameras={"case": cam},
                    bridge_url="http://192.168.1.20:4665/p/u1/live")
        s2 = st.validate(dict(base, camera="case"), fresh(), e2)
        got = bool(st.camera_rtsp(s2, e2))
        link = st.live_link(s2, e2)
        check(f"RTSP only ({cam['stream'] or cam['snapshot']}): "
              f"{'the camera bridge, never the RTSP address' if want else 'its own page'}",
              got is want and "rtsp" not in link.lower()
              and (link == e2.bridge_url) is want, (got, link))


def run_custom_kept_tests():
    """A custom notification that doesn't load (a mistake typed in the
    file, a template an update no longer accepts) stays in the file
    through a save of something else: it used to be deleted for good."""
    print("custom notifications that don't load are kept")
    with tempfile.TemporaryDirectory() as w:
        cfgdir = os.path.join(w, "config")
        os.makedirs(cfgdir)
        store = st.Store(cfgdir, w, name="U1")
        s = st.validate({"custom": [dict(
            st.CUSTOM_DEFAULT, name="good",
            when="printer.extruder.temperature > 5", title="T",
            contents="C")]}, store.load())
        store.save(s)
        with open(store.settings_path, "a") as f:
            f.write("\n[pushraker custom broken_one]\n"
                    "notification: on, default, no_email\n"
                    "when: printer.extruder.temperature >>> 5\n"
                    "title: Hello\ncontents: line {{ 1 +\n")
        s = store.load()
        check("the broken one isn't loaded, the good one is",
              [c["name"] for c in s["custom"]] == ["good"])
        store.save(st.validate({"bed_cool_temp": 41}, s))
        with open(store.settings_path) as f:
            text = f.read()
        check("...and is still in the file after a save, as it was typed",
              "[pushraker custom broken_one]" in text
              and "when: printer.extruder.temperature >>> 5" in text
              and "contents: line {{ 1 +" in text, text[-400:])
        s = store.load()
        check("...the good one still loads, the kept one still kept",
              [c["name"] for c in s["custom"]] == ["good"]
              and [k["name"] for k in s["custom_kept"]] == ["broken_one"])
        s = st.validate({"custom": s["custom"] + [dict(
            st.CUSTOM_DEFAULT, name="Broken_One", when="true", title="T",
            contents="C")]}, s)
        store.save(s)
        s = store.load()
        check("...one made with its name: both there, never two sections "
              "of one name",
              sorted(c["name"] for c in s["custom"]) == ["Broken_One",
                                                         "good"]
              and [k["name"] for k in s["custom_kept"]] == ["broken_one_2"],
              s.get("custom_kept"))


def run_buttons_roundtrip_tests():
    """Buttons saved with no UI link and no typed plugin link load back as
    saved (the plugin links block once sat inside the buttons' if/elif and
    turned every such load into the old migration: all three buttons
    gone, 21 Dec)."""
    import tempfile
    d = tempfile.mkdtemp()
    store = st.Store(d, d, "Martha")
    s = st.validate({"buttons": {"slots": [{"kind": "ui"}, {"kind": "camera"},
                                           {"kind": "none"}],
                                 "fault": {"kind": "error"}}},
                    store.load(), None)
    store.save(s)
    got = st.Store(d, d, "Martha").load()["buttons"]
    check("buttons: saved without a UI link, loaded as saved",
          [x["kind"] for x in got["slots"]] == ["ui", "camera", "none"], got)
    s = st.validate({"plugin_links": {"happy_hare": "http://10.0.0.5:8291/"}},
                    st.Store(d, d, "Martha").load(), None)
    store.save(s)
    back = st.Store(d, d, "Martha").load()
    check("buttons: a typed plugin link doesn't change them either",
          [x["kind"] for x in back["buttons"]["slots"]] == ["ui", "camera", "none"]
          and back["plugin_links"] == {"happy_hare": "http://10.0.0.5:8291/"}, back["plugin_links"])


def run_note_buttons_tests():
    """A notification's own buttons: kept, checked, and in the addresses."""
    print("A notification's own buttons")
    env = st.Env(cameras=ENV.cameras, error_index_url="https://w.example/e",
                 spoolman_url="http://192.168.1.20:7912")
    shop = {"id": "c1", "name": "Shop cam",
            "url": "http://10.0.0.7/a;b"}
    base = dict(server="https://ntfy.example.com", topic="u1",
                printer_url="http://192.168.1.5/", enabled=True,
                live_camera="http://192.168.1.5:8080/", provider="ntfy",
                buttons={"slots": [{"kind": "ui"}, {"kind": "camera"},
                                   {"kind": "auto"}],
                         "fault": {"kind": "error"}, "custom": [shop]})
    door = {"name": "door", "title": "Door", "buttons": "none,,custom:c1"}
    v = st.validate(dict(base, templates={
        "complete": {"buttons": ["", "", "custom:c1"]},
        "paused": {"buttons": ",,"}}, custom=[door]), fresh(), env)
    check("kept as three choices; all at the default: nothing kept",
          v["templates"] == {"complete": {"buttons": ",,custom:c1"}}
          and v["custom"][0]["buttons"] == "none,,custom:c1",
          v["templates"])
    with tempfile.TemporaryDirectory() as d:
        store = st.Store(d, d, "Martha")
        store.save(v)
        back = st.Store(d, d, "Martha").load()
    check("written to pushraker.conf and read back",
          back["templates"].get("complete") == {"buttons": ",,custom:c1"}
          and back["custom"][0]["buttons"] == "none,,custom:c1",
          (back["templates"], back["custom"]))
    old = st.validate({"custom": [{"name": "old", "title": "x"}]}, v, env)
    check("a custom notification from before: the default",
          old["custom"][0]["buttons"] == ",,")
    for raw in ("ui", "ui,,,", "ui,toaster,", "custom:../x,,"):
        for data in ({"templates": {"complete": {"buttons": raw}}},
                     {"custom": [dict(door, buttons=raw)]}):
            try:
                st.validate(data, v, env)
                ok = False
            except st.ConfigError:
                ok = True
            check(f"refused: {raw} ({list(data)[0]})", ok)
    hand = st.parse_section({"complete_buttons": "ui,toaster,"}, fresh())
    check("...typed so in pushraker.conf: the default, the rest loads",
          "buttons" not in (hand["templates"].get("complete") or {}))
    gone = st.validate({"buttons": dict(v["buttons"], custom=[])}, v, env)
    check("its custom button deleted: the default again",
          gone["templates"] == {} and gone["custom"][0]["buttons"]
          == "none,,", (gone["templates"], gone["custom"][0]["buttons"]))
    stale = dict(v, buttons=dict(v["buttons"], custom=[]))
    check("...gone from the file by hand: the default is sent",
          [t for _, t, _ in st.button_items(stale, "complete", env)]
          == ["Web UI", "Live Camera", "Spoolman"])
    # The address with other buttons: written as row_url writes it
    plain = dict(v, templates={})
    items = st.button_items(v, "complete", env)
    for name, kw in {
            "ntfy": {}, "ntfy with a token": {"auth": "token",
                                              "secret": "tk_x"},
            "ntfy with a name and password": {
                "auth": "basic", "username": "me", "secret": "p&w"},
            "Pushover": {"provider": "pushover", "pushover_user": "u" * 30,
                         "secret": "s" * 30, "pushover_device": ""},
            "Telegram (its links are in the text)": {
                "provider": "telegram", "secret": "1:a",
                "telegram_chat": "5"}}.items():
        one = dict(st.defaults("U1"), auth="none", username="",
                   secret="", **{k: x for k, x in plain.items()})
        one.update(auth="none", username="", secret="",
                   server="https://ntfy.example.com", topic="u1",
                   provider="ntfy")
        one.update(kw)

        def parts(u):
            a, _, q = u.partition("?")
            return a, sorted(q.split("&"))
        want = st.row_url(dict(one, templates=v["templates"]),
                          "complete", "high", env)
        got = st.with_buttons(st.row_url(one, "complete", "high", env),
                              items)
        check(f"{name}: the address as if the editor had chosen "
              "them", parts(got) == parts(want), (got, want))
        none = st.row_url(dict(one, templates={"complete": {
            "buttons": "none,none,none"}}), "complete", "high", env)
        check("...and with none", parts(st.with_buttons(want, []))
              == parts(none), none)
    # A fault's third button: kept under its own drop-down
    err = ("error", "Error page", "https://w.example/e")

    def kinds(slots, own=",,"):
        s = dict(v, buttons=dict(v["buttons"], slots=[
            {"kind": k} for k in slots]),
            templates={"error": {"buttons": own}})
        return [x and x[0] for x in st.button_slots(s, "error", env)]
    check("a fault: the error page is the third, also after an empty one",
          kinds(["ui", "camera", "spoolman"]) == ["ui", "camera", "error"]
          and kinds(["ui", "none", "none"]) == ["ui", None, "error"]
          and st.button_slots(v, "error", env)[2] == err)
    check("...with room before the third, none is lost (as before)",
          kinds(["none", "camera", "spoolman"])
          == ["camera", "spoolman", "error"])
    check("...the third chosen, none too: that",
          kinds(["ui", "camera", "none"], ",,none") == ["ui", "camera", None]
          and kinds(["ui", "camera", "none"], ",,spoolman")
          == ["ui", "camera", "spoolman"])
    check("...the error page on the first: not twice",
          kinds(["ui", "camera", "spoolman"], "error,,")
          == ["error", "camera", "spoolman"])
    # A camera bridge is on for a notification's own button too
    off = {"buttons": {"slots": [{"kind": "none"}] * 3, "fault": {}}}
    check("the camera bridge: on when a notification's button is the Live "
          "Camera", st.bridge_in_use(dict(off))["live_camera"] == ""
          and st.bridge_in_use(dict(off, templates={"paused": {
              "buttons": ",camera,"}}))["live_camera"] == "bridge")
    # Pushraker's own notifications, set for every printer
    dst = json.loads(json.dumps(v))
    st.copy_universal({"templates": {"pushraker_error": {
        "buttons": "ui,,custom:c1"}, "pushraker_update": {
            "buttons": ",,custom:c1"}}}, dst)
    check("a system notification copied to every printer: without one "
          "printer's custom button", dst["templates"].get(
              "pushraker_error") == {"buttons": "ui,,"}
          and not dst["templates"].get("pushraker_update"),
          dst["templates"])


def run_review_24dec_tests():
    print("Review of 24 Dec: lookups kept, buttons, a file's camera")
    work = tempfile.mkdtemp(prefix="pushraker-lookup-")
    try:
        s = st.validate({"destinations": [
            dict(id="tg", type="telegram", enabled=True, name="TG",
                 secret="123456:abcdefghijklmnopqrstuvwxyzABCDEFGHI"),
            dict(id="mail", type="email", enabled=False, name="M")]},
            fresh(), ENV)
        d = s["destinations"][0]
        d["lookup_failed"] = "Send the bot a message"
        shared = st.DestinationStore(work)
        shared.save(s["destinations"])
        back = shared.load()
        check("a Telegram chat one printer didn't find: not in the file "
              "every printer reads", not back[0].get("lookup_failed"),
              back[0])
        back[0]["secret"] = d["secret"]
        rows = {r: dict(v, to=["tg"] if r == "complete" else [])
                for r, v in s["rows"].items()}
        mine = dict(s, enabled=True, rows=rows)

        def marked(**kw):
            return st.mark_problems(json.loads(json.dumps(dict(
                mine, destinations=back, **kw))), ENV)["destinations"][0]
        got = marked()
        check("...a printer without a chat: marked after a restart, and "
              "looked up again", got.get("problem_field") == "telegram_chat"
              and got["lookup_failed"], got)
        got = marked(dest_channels={"tg": "111"})
        check("...one with a chat of its own: not", not got.get("problem")
              and not got["lookup_failed"], got)
        got = marked(rows={r: dict(v, to=[]) for r, v in rows.items()})
        check("...nor one that sends nothing there", not got.get("problem"),
              got)
        got = marked(enabled=False)
        check("...nor one with its notifications off",
              not got.get("problem"), got)
        ntfy = st.validate({"destinations": [dict(
            id="tg", type="ntfy", enabled=True, name="TG", topic="t",
            server="http://10.0.0.2")]}, s, ENV)["destinations"][0]
        check("...made another kind of destination: not marked for it",
              not ntfy.get("lookup_failed"), ntfy)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    slots = [{"kind": "ui"}, {"kind": "camera"}, {"kind": "none"}]
    a = st.validate({"buttons": {"slots": slots,
                                 "fault": {"kind": "error"}}}, fresh(), ENV)
    b = st.validate({"buttons": {"slots": slots}}, a, ENV)
    check("buttons sent without the fault button: it stays",
          b["buttons"]["fault"] == {"kind": "error"}, b["buttons"])
    v6 = dict(fresh(), printer_url="http://[fd00::1]/")
    link = st.spoolman_link(v6, st.Env(
        cameras={}, spoolman_url="http://localhost:7912",
        error_index_url="", name="U1"))
    check("Spoolman on a printer with an IPv6 address: a link that opens",
          link == "http://[fd00::1]:7912/", link)
    for kind, ident in (("stock", "complete"), ("custom", "mine")):
        said = problem_of(lambda: st.notification_values(
            fresh(), kind, ident, {"camera": ["x"], "title": "t",
                                   "contents": "c"}, ENV, {"case"}))
        check(f"a notification file whose camera is a list ({kind}): said "
              "so", "camera is a camera's name" in str(said), said)
    urls = {"Printer": "http://a/1", "Grafana": "http://a/2",
            "Grafana!": "http://a/3", "\u0430": "http://a/4",
            "\u0431": "http://a/5"}

    def hook(*names):
        w = fresh()
        w["name"], w["webhook_url"] = "U1", "https://example.com/h"
        w["buttons"] = {
            "slots": [{"kind": "custom", "id": f"c{i + 1}"}
                      for i in range(len(names))]
            + [{"kind": "none"}] * (3 - len(names)),
            "fault": {"kind": "none"},
            "custom": [{"id": f"c{i + 1}", "name": n, "url": urls[n]}
                       for i, n in enumerate(names)]}
        return hook_url(w, "complete", ENV)
    got = hook("Printer", "Grafana", "Grafana!")
    check("a webhook's button called as one of its own fields, or as "
          "another button: a field of its own", ":printer=U1" in got
          and got.count(":printer=") == 1
          and ":c1_printer=http%3A%2F%2Fa%2F1" in got
          and ":grafana=http%3A%2F%2Fa%2F2" in got
          and ":c3_grafana_=" not in got
          and ":grafana_=http%3A%2F%2Fa%2F3" in got, got)
    got = hook("\u0430", "\u0431")
    check("...two in letters a field can't have: the first as it was, the "
          "second not lost", ":_=http%3A%2F%2Fa%2F4" in got
          and ":c2__=http%3A%2F%2Fa%2F5" in got, got)


# What is on purpose not in a backup, a Reset part or a notification's
# file, and why. Anything else a new setting must have a place for:
# settings.RESET_SECTIONS or part_keys, and ROW_OPTIONS for one under a
# notification's row
NO_PART = {
    "destinations": "a part of its own, shared by every printer",
    "do_not_disturb": "with the destinations: backup_file",
    "hooks": "secret addresses: a backup has their names only (General)",
}
# General takes whatever no other part names, so what belongs there is said
# here: progress_values, forgotten in Stock's list, was General's unseen
GENERAL = {"format", "enabled", "remote_host", "camera", "camera_none",
           "name", "timezone", "browser_timezone", "console",
           "external_gcode", "history_enabled", "mainsail_link", "countdown",
           "picture_light", "picture_turn", "macros_update", "mute_codes", "reminders",
           "time_left", "dest_channels", "system_channels",
           "cost_currency", "cost_per_kg", "cost_watts", "cost_kwh"}
NO_RESET = {k: "stays with the destinations it is for"
            for k in st.ASSIGNMENT_KEYS}
DEST_LEFT_OUT = dict(
    {k: "a token, password or secret address" for k in st.SECRET_FIELDS},
    **{k: "which service the secret is for" for k in st.SECRET_SCOPES},
    lookup_failed="found out again when it's saved")
NOTE_LEFT_OUT = {
    "topic": "on a public server, whoever knows it reads it",
    "to": "each install's own destinations"}


def everything_set():
    """Settings with not one left at its default (checked by the test: a
    new setting has to be added here)."""
    s = st.validate({"destinations": [
        {"id": "d1", "type": "ntfy", "name": "Phone",
         "server": "https://ntfy.example.com", "auth": "token",
         "secret": "tk_abc"},
        {"id": "d2", "type": "email", "name": "Post", "email_port": 465,
         "email_host": "smtp.example.com", "email_security": "ssl",
         "email_username": "me", "email_password": "pw",
         "email_from": "a@example.com"}]}, fresh(), ENV)
    rows = {r: {"to": ["d2"], "priority": "high" if s["rows"][r][
        "priority"] != "high" else "low"} for r in st.ROW_IDS}
    bt = {"slots": [{"kind": "custom", "id": "c1"}, {"kind": "none"},
                    {"kind": "spoolman"}], "fault": {"kind": "ui"},
          "urls": {"ui": ":81/x", "spoolman": "http://spools.example.com"},
          "custom": [{"id": "c1", "name": "Grafana",
                      "url": "http://grafana.example.com"}]}
    # (what is set for the preview, of a value the contents use)
    kept = {"job.file": "cube"}
    tpl = {r: {"title": "T " + r, "contents": "C {{ job.file }} " + r,
               "conditions": kept, "card": False,
               "limit": 5, "remind": 15, "topic": "own-topic", "camera": "case",
               "remaining": False, "buttons": "custom:c1,none,"}
           for r in st.TEMPLATE_KEYS}
    s = st.validate({
        "enabled": True, "printer_url": "http://10.0.0.9:81/x",
        "remote_host": "10.0.0.9", "live_camera": "bridge",
        "camera": "case", "name": "Martha",
        "timezone": "Europe/Athens", "browser_timezone": "Europe/Paris",
        "console": "none", "layers_complete": 3,
        "first_layer_objects": "once", "filament_change_events": "loaded",
        "complete_objects": "once", "filament_low_percent": 20,
        "filament_low_grams": 77, "filament_unknown": False,
        "external_gcode": False, "history_enabled": False,
        "picture_light": True, "picture_turn": "no", "macros_update": False,
        "progress_marks": "25,75", "progress_values": "26,51,76",
        "progress_update": True, "progress_over": 12,
        "time_left": "slicer_first_layer", "mainsail_link": "shown",
        "driver_temp": 99, "bed_cool_temp": 33, "reconnect_minutes": 7,
        "maintenance_repeat_days": 3, "maintenance_repeat_times": 4,
        "countdown": 9, "upcoming_pause_layers": 5, "report_interval": 45,
        "dryer_humidity": 22, "mmu_humidity": 23, "disk_limit": "5%", "update_times": "07:15", "update_days": "mon",
        "update_notify": "always", "update_ignore": "klipper",
        "mute_codes": "0002-0532-0000-0002",
        "cost_currency": "$", "cost_per_kg": "PLA=20",
        "cost_watts": "120", "cost_kwh": "0.64",
        "rows": rows, "templates": tpl, "buttons": bt,
        "dest_channels": {"d1": "mine", "d2": "b@example.com"},
        "system_channels": {"d1": "system", "d2": "c@example.com"},
        "do_not_disturb": ["sat 00:00-24:00 off to=d1 on=*"],
        "plugin_links": {"afc": "http://10.0.0.9:7912"},
        "reminders": [{"id": "abcd1234", "name": "Grease", "every": 300,
                       "used": 12}],
        "custom": [dict(st.CUSTOM_DEFAULT, name="hot", when="1 > 0",
                        title="Hot", contents="Very {{ job.file }}",
                        conditions=kept, image="render",
                        camera="case", topic="own-topic", card=False,
                        limit=10, buttons="ui,none,custom:c1",
                        repeat="minutes", repeat_minutes=20, priority="max",
                        evaluate="layer", to=["d1"], email=False)]},
        s, ENV)
    s["custom_kept"] = [{"name": "newer", "items": {
        "notification": "on, high, email, to=d1+d2", "when": "a\nb",
        "topic": "own-topic", "evaluate": "someday"}}]
    s["hooks"] = [{"name": "Octo", "key": "k" * 32}]
    return s


def _no_secrets(s):
    out = json.loads(json.dumps(s))
    out.pop("hooks")
    for d in out["destinations"]:
        for k in list(DEST_LEFT_OUT) + list(st.PROBLEM_KEYS):
            d.pop(k, None)
    return out


def _restored(now, file, parts, ids=None):
    """A backup file's printer put onto `now`, as the component does."""
    rd = st.backup_read(json.loads(json.dumps(file)))
    p, data = rd["printers"][0], json.loads(json.dumps(now))
    if rd["destinations"] is not None:
        data["destinations"], ids = st.restore_destinations(
            rd["destinations"], now["destinations"])
        st.remap_destinations(p["settings"], ids)
    st.whole_notes(p["settings"], now, p["knows"])
    for k in {k for x in parts for k in st.part_keys(p["settings"], x)}:
        if k in p["settings"]:
            data[k] = p["settings"][k]
    if "buttons" in parts:
        data = st.whole_buttons(data)
    return st.validate(data, now, ENV)


def run_every_setting_tests():
    print("Every setting is backed up, restored, reset and exported")
    s, new = everything_set(), fresh()
    # (camera_none: "none" chosen in place of a camera, tried below)
    same = [k for k in new if s[k] == new[k]
            and k not in ("format", "camera_none")]
    check("the test sets every setting there is", not same, same)
    same = [f"{r}.{k}" for r in st.ROW_IDS for k in ("priority", "to")
            if s["rows"][r][k] == new["rows"][r][k]]
    c = s["custom"][0]
    same += ["custom." + k for k in st.CUSTOM_DEFAULT
             if c[k] == st.CUSTOM_DEFAULT[k]
             and k not in ("enabled", "email")]
    got = {k for x in s["templates"].values() for k in x}
    same += ["template." + k for k in st.TEMPLATE_FIELDS
             if k not in got and k != "image"]
    check("...in every row, template and custom notification", not same,
          same)
    check("the lists of what is left out name settings there are",
          set(NO_PART) | set(NO_RESET) <= set(new)
          and set(DEST_LEFT_OUT) <= set(st.DEST_DEFAULTS)
          and set(NOTE_LEFT_OUT) <= set(st.CUSTOM_DEFAULT))

    where = {k: [x for x in st.BACKUP_PARTS if k in st.part_keys(s, x)]
             for k in s}
    lost = {k: v for k, v in where.items()
            if len(v) != (0 if k in NO_PART else 1)}
    check("each is in one part of a backup, or on the list", not lost, lost)
    got = set(st.part_keys(s, "general"))
    check("General holds what it should, and no setting forgotten by "
          "another part", got == GENERAL, got ^ GENERAL)
    keys = set()
    for x in ("general", "buttons", "stock", "custom", "destinations"):
        keys |= set(st.reset(s, new, [x])[2])
    lost = set(new) - keys - set(NO_RESET)
    check("...and of Reset", not lost, lost)
    under = set(st.RESET_SECTIONS["stock"][0]) - {"rows", "templates"}
    opts = [o for v in st.ROW_OPTIONS.values() for o in v]
    check("each setting under a stock notification is in its file, once",
          sorted(opts) == sorted(under), set(opts) ^ under)
    check("...and each of a notification's own settings",
          set(st.TEMPLATE_FIELDS) - set(st.FILE_TEMPLATE_FIELDS)
          <= set(NOTE_LEFT_OUT)
          and set(st.CUSTOM_DEFAULT) - set(st.FILE_CUSTOM_FIELDS)
          <= set(NOTE_LEFT_OUT))

    with tempfile.TemporaryDirectory() as d:
        store = st.Store(d, d, "U1")
        store.save(s)
        got = store.load()
    lost = [k for k in new if got[k] != s[k] and k != "destinations"]
    check("all of it is in the settings file", not lost,
          [(k, got[k], s[k]) for k in lost][:2])

    file = st.backup_file(
        [st.backup_printer(s, "1", "U1", list(st.BACKUP_PARTS))],
        st.backup_destinations(s), "1", "",
        quiet={"times": s["do_not_disturb"]})
    dest = file["destinations"][0]
    check("a destination's settings are in the backup, or on the list",
          set(st.DEST_DEFAULTS) - set(dest) == set(DEST_LEFT_OUT),
          set(st.DEST_DEFAULTS) - set(dest))
    text = json.dumps(file)
    check("...no token, password or secret address is", not any(
        x in text for x in ("tk_abc", '"pw"', "k" * 32)))
    empty, _, _ = st.reset(s, new, ["all"])
    check("Reset, everything: a new install's settings (and what the file "
          "kept because it couldn't be read goes)",
          empty.pop("destinations_kept", None) == [] and empty == new)
    back = _no_secrets(_restored(empty, file, st.BACKUP_PARTS))
    was = _no_secrets(s)
    # (its own request: component._ep_do_not_disturb)
    back["do_not_disturb"] = st.dnd_moved(
        st.backup_read(file)["do_not_disturb"]["times"],
        {x["id"]: x["id"] for x in was["destinations"]}, {})
    lost = [k for k in was if back[k] != was[k]]
    check("backed up, reset, restored: every setting is back", not lost,
          [(k, back[k], was[k]) for k in lost][:2])
    for part in st.BACKUP_PARTS:
        file = st.backup_file([st.backup_printer(s, "1", "U1", [part])],
                              st.backup_destinations(s), "1", "")
        less = dict(s, templates=dict(s["templates"]))
        less, _, _ = st.reset(less, new, [part])
        back = _no_secrets(_restored(less, file, [part]))
        lost = [k for k in was if back[k] != was[k]
                # (General's reset takes the links made from its remote
                # address: they are Buttons/links' in the file)
                and not (part == "general"
                         and k in ("printer_url", "live_camera"))]
        check(f"...{part} alone: the same", not lost,
              [(k, back[k], was[k]) for k in lost][:2])

    s2 = st.validate({"camera": "", "camera_none": True}, s, ENV)
    back = _restored(st.reset(s, new, ["general"])[0], st.backup_file([
        st.backup_printer(s2, "1", "U1", ["general", "stock"])], None, "1", ""), ["general"])
    check("...no camera, chosen on purpose, too",
          s2["camera_none"] and back["camera_none"], back["camera_none"])
    lost = []
    for rid in st.ROW_IDS:
        n = dict(st.template(s, rid), **{
            k: s["rows"][rid][k] for k in ("enabled", "priority", "email")},
            **{o: s[o] for o in st.ROW_OPTIONS.get(rid, ())})
        n.pop("topic")
        kind, ident, n, _ = st.notification_read(
            {"pushraker_notification": 1, "kind": "stock", "id": rid,
             "notification": n})
        out = st.notification_export(st.notification_values(
            s, kind, ident, n, ENV, {"case"}), kind, ident, "1", "U1")
        kind, ident, n, unused = st.notification_read(
            json.loads(json.dumps(out)))
        got = st.notification_values(
            dict(new, buttons=s["buttons"]), kind, ident, n, ENV, {"case"})
        if unused or got["options"] != {
                o: s[o] for o in st.ROW_OPTIONS.get(rid, ())}:
            lost.append((rid, unused, got["options"]))
    check("a notification exported and imported on a new install has every "
          "setting under it", not lost, lost[:2])


def run_restore_whole_tests():
    print("A restored part is what the backup holds, edited since or not")
    s = everything_set()
    new = dict(fresh(), destinations=s["destinations"])
    new = st.validate({"rows": {r: {"to": ["d1"]} for r in st.ROW_IDS}},
                      new, ENV)
    dests = st.backup_destinations(s)

    def back(was, now, parts, change=None, version="1"):
        p = st.backup_printer(was, version, "U1", list(parts))
        if change:
            change(p)
        return _no_secrets(_restored(now, st.backup_file(
            [p], dests, version, ""), parts))

    def differ(got, want, part):
        # (printer_url: made from General's remote access IP or hostname)
        keys = [k for k in st.part_keys(want, part) if k not in (
            "camera_none", "printer_url")]
        return [(k, got[k], want[k]) for k in keys if got[k] != want[k]]
    for part in st.BACKUP_PARTS:
        # (its own buttons are the Buttons/links part's)
        parts = {part, "buttons"} if part in ("stock", "custom") else {part}
        lost = differ(back(new, s, parts), _no_secrets(new), part)
        check(f"{part}: everything at its default in the backup, every "
              "setting edited since: the defaults", not lost, lost[:2])
        lost = differ(back(s, new, parts), _no_secrets(s), part)
        check("...and the other way round", not lost, lost[:2])
    lost = []
    for key in st.TEMPLATE_KEYS:
        whole = s["templates"].get(key) or {}
        for f in whole:
            if f.endswith("_language"):
                continue
            # (conditions go with the text that uses them)
            just = {k: whole[k] for k in (f, *(
                ["contents"] if f == "conditions" else []))}
            got = back(dict(s, templates={key: just}), s,
                       {"stock", "buttons"})["templates"]
            if got != {key: just}:
                lost.append((key, f, got.get(key)))
    check("one field changed in the backup, all of them since: that one "
          "alone, for every field of every notification", not lost, lost[:2])
    # Files from older versions: what they don't know stays

    def old(*fields):
        def change(p):
            p.pop("knows")
            p["settings"].pop("custom_kept", None)
            p["settings"].get("buttons", {}).pop("urls", None)
            p["settings"].get("buttons", {}).pop("custom", None)
            for t in list(p["settings"].get("templates", {}).values()) \
                    + p["settings"].get("custom", []):
                for f in fields:
                    t.pop(f, None)
        return change
    plain = dict(new, custom=[dict(st.CUSTOM_DEFAULT, name="hot",
                                   title="Was", to=["d1"], enabled=True)])
    for version, fields in (("0.5.0b2", ("buttons", "remind")),
                            ("0.4.8", ("buttons", "limit", "remind"))):
        got = back(plain, s, st.BACKUP_PARTS, old(*fields), version)
        want = {k: {f: v for f, v in t.items() if f in fields}
                for k, t in s["templates"].items()}
        check(f"a backup of {version}: a notification's {fields} stay, the "
              "rest goes back to the default", got["templates"] == {
                  k: v for k, v in want.items() if v}, got["templates"].get(
                      "complete"))
        c = got["custom"][0]
        check("...a custom one's too", c["title"] == "Was" and c["card"]
              and c["buttons"] == s["custom"][0]["buttons"]
              and c["limit"] == (s["custom"][0]["limit"]
                                 if "limit" in fields else 0), c)
        check("...and the Button/link URLs and what couldn't be loaded",
              got["buttons"]["urls"] == {
                  "spoolman": s["buttons"]["urls"]["spoolman"]}
              and got["buttons"]["custom"] == s["buttons"]["custom"]
              and got["custom_kept"] == s["custom_kept"], got["buttons"])


def run_moved_settings_tests():
    print("Backups from before a setting changed parts")
    s = everything_set()
    p = st.backup_printer(s, "1", "U1", ["general"])
    p["settings"].pop("time_left")
    p["settings"]["progress_values"] = "30,60,90"
    file = st.backup_file([p], None, "1", "")
    got = _restored(s, file, ["general"])
    check("General alone, which held Progress's percentages: restored",
          got["progress_values"] == "30,60,90", got["progress_values"])
    p = st.backup_printer(s, "1", "U1", ["stock"])
    p["settings"]["time_left"] = "filament"
    got = _restored(s, st.backup_file([p], None, "1", ""), ["stock"])
    check("Stock alone, which held the time-left method: restored",
          got["time_left"] == "filament", got["time_left"])


def run_kept_backup_tests():
    print("Custom notifications that couldn't be loaded, in a backup")
    s = everything_set()
    p = st.backup_printer(s, "1", "U1", ["custom"], assignments=False)
    kept = p["settings"]["custom_kept"][0]["items"]
    check("without the destinations: nothing about them",
          kept["notification"] == "on, high, email" and "topic" not in kept,
          kept)
    st.remap_destinations(s, {"d2": "d7"})
    check("restored elsewhere: its destinations as they are there",
          s["custom_kept"][0]["items"]["notification"]
          == "on, high, email, to=d7", s["custom_kept"])
    bad = [{"name": "a]\n[pushraker", "items": {}},
           {"name": "ok", "items": {"x\ny": "1", "a": "1\r\n[pushraker]",
                                    "b": 3}}, 7]
    got = st.validate({"custom_kept": bad}, fresh(), ENV)["custom_kept"]
    check("a made-up file: only what can stand as one section",
          got == [{"name": "ok", "items": {"a": "1\n[pushraker]"}}], got)
    with tempfile.TemporaryDirectory() as d:
        store = st.Store(d, d, "U1")
        store.save(dict(fresh(), custom_kept=got, name="Right"))
        check("...and the settings file still reads",
              store.load()["name"] == "Right")


def run_unfinished_save_tests():
    print("What stops a save: a destination not set up doesn't")
    none = {r: {"to": []} for r in st.ROW_IDS}
    for kind in st.DEST_TYPES:
        for on in (True, False):
            got = st.validate({"enabled": on, "destinations": [
                {"id": "d1", "type": kind, "name": "New"}]}, fresh(), ENV)
            d = got["destinations"][0]
            check(f"{kind}, nothing filled in, notifications "
                  f"{'on' if on else 'off'}: saved, not sent to",
                  d.get("problem") and not st.configured(got), d)
    ntfy = {"id": "d1", "type": "ntfy", "name": "New",
            "server": "https://ntfy.example.com"}
    got = st.validate({
        "enabled": True, "destinations": [ntfy], "dest_channels": {"d1": ""},
        "rows": dict(none, pushraker_error={"to": ["d1"]})}, fresh(), ENV)
    d = got["destinations"][0]
    check("no topic for System notifications: saved, the field named",
          d["problem_field"] == "system_channels", d)
    for d in (ntfy, {"id": "d1", "type": "email", "name": "New",
                     "email_host": "smtp.example.com",
                     "email_from": "a@example.com"}):
        try:
            st.validate({"enabled": True, "destinations": [d], "rows": none,
                         "dest_channels": {"d1": ""}}, fresh(), ENV)
            why = ""
        except st.ConfigError as e:
            why = str(e)
        check(f"{d['type']}, nothing sent to it yet, no topic or "
              "recipients: saved", not why, why)
    for what, dests in (("a name taken", [ntfy, dict(ntfy, id="d2")]),
                        ("a control character",
                         [dict(ntfy, server="https://a\x01b")]),
                        ("a port that's no number",
                         [{"id": "d1", "type": "email", "name": "New",
                           "email_port": "x"}]),
                        ("no type", [dict(ntfy, type="")])):
        try:
            st.validate({"destinations": dests}, fresh(), ENV)
            check(f"{what}: refused", False)
        except st.ConfigError as e:
            check(f"{what}: refused", bool(str(e)))


def run_removed_destination_tests():
    print("A removed destination leaves nothing behind")
    s = everything_set()
    got = st.validate({"destinations": [
        d for d in s["destinations"] if d["id"] == "d2"]}, s, ENV)
    check("its topics go with it, the printer's and the system "
          "notifications'", got["dest_channels"] == {"d2": "b@example.com"}
          and got["system_channels"] == {"d2": "c@example.com"},
          (got["dest_channels"], got["system_channels"]))
    left = dict(got, system_channels={"d1": "old", "d2": "x"})
    check("...one left from before isn't given to the page",
          st.public_view(left, ENV, False, "1")["system_channels"]
          == {"d2": "x"})
    st.copy_universal({"channels": {"d1": "old", "d2": "y"}}, left)
    check("...nor taken from the system notifications' own settings",
          left["system_channels"] == {"d2": "y"}, left["system_channels"])


def run_emptied_topic_tests():
    """What is wrong with the system notifications' topic or recipients,
    or missing for one printer, stops only what it concerns."""
    print("The system notifications' own topic")
    s = everything_set()
    s["enabled"] = True
    s["rows"] = {r: dict(v, to=["d1", "d2"]) for r, v in s["rows"].items()}

    def both(**kw):
        got = st.mark_problems(dict(json.loads(json.dumps(s)), **kw), ENV)
        ss = st.system_settings(got)
        return got, [
            {v["dest_id"] for v in st.push_views(x) + st.email_views(x)}
            for x in (got, ss)]
    got, to = both()
    check("set: the printer's and theirs both go", to == [
        {"d1", "d2"}, {"d1", "d2"}], (to, got["destinations"]))
    for kind, sysch in (("none set", {}),
                        ("empty, as 0.5.0 beta 2 could keep it",
                         {"d1": "", "d2": ""})):
        got, to = both(system_channels=sysch)
        check(f"{kind}: the printer's, for all of them, no problem",
              to == [{"d1", "d2"}] * 2 and not any(
                  d.get("problem") for d in got["destinations"])
              and "/mine" in st.render_options(got, ENV)["pushraker_error"],
              (to, got["destinations"]))
    got = st.validate({"system_channels": {"d1": "", "d2": ""}}, s, ENV)
    check("emptied on the page: none of their own is kept",
          got["system_channels"] == {} and not any(
              d.get("problem") for d in got["destinations"]),
          got["system_channels"])
    for ident, wrong in (("d1", "no/good topic"), ("d2", "not an address")):
        got, to = both(system_channels={ident: wrong})
        d = next(x for x in got["destinations"] if x["id"] == ident)
        check(f"{wrong!r}: marked, only the system notifications stop",
              d.get("problem_field") == "system_channels" and to == [
                  {"d1", "d2"}, {"d1", "d2"} - {ident}], (to, d))
        check("...a backup can still be sent there, and it is set up",
              st.dest_ready(got, d) and not st._stopped(got, d), d)
    got, to = both(dest_channels={"d1": "", "d2": ""})
    check("this printer's missing: theirs, with their own, still go",
          to == [set(), {"d1", "d2"}] and all(
              d.get("problem_field") in ("topic", "email_to")
              for d in got["destinations"]), (to, got["destinations"]))
    got, to = both(dest_channels={"d1": "", "d2": "b@example.com"},
                   system_channels={"d1": "no/good topic"})
    check("...both wrong: nothing goes there", to == [{"d2"}, {"d2"}], to)


def run_discord_down_tests():
    print("Discord not answering while something else is saved")
    from pushraker import discord as dc
    s = dict(fresh(), enabled=True, dest_channels={"dc": "1" * 18})
    d = dict(st.new_destination("discord_dm", "dc"), name="DC", enabled=True,
             secret="M" * 24 + "." + "a" * 6 + "." + "b" * 30)
    real = dc.bot_info, dc.bot_servers

    def looked(answer, servers=1):
        dc.bot_info = lambda token: answer
        dc.bot_servers = lambda token: servers
        x = dict(s, destinations=[dict(d)])
        st.dest_lookups(x)
        return x
    try:
        got = looked((None, "Discord could not be reached"))
        check("a destination that works still does", len(st.push_views(
            got)) == 1 and not got["destinations"][0].get("problem"),
            got["destinations"][0])
        got = looked((None, st.i18n.t("srv.set.discord.refused")))
        check("...its token refused: marked", got["destinations"][0].get(
            "problem") and not st.push_views(got), got["destinations"][0])
        got = looked(({"id": "5"}, ""))
        check("...this printer's own user isn't made every printer's",
              len(st.push_views(got)) == 1
              and got["destinations"][0]["discord_user"] == "",
              got["destinations"][0])
    finally:
        dc.bot_info, dc.bot_servers = real


def run_topic_used_tests():
    print("Which topic a notification goes to")
    s = everything_set()
    s["templates"], d = {}, s["destinations"][0]
    d["topic"] = "printer"
    url = st.row_url(st.view(s, d), "complete", "default", ENV)
    check("this printer's, not the destination's old one",
          "/mine?" in url and "/printer?" not in url, url)
    url = st.row_url(st.view(st.system_settings(s), d), "pushraker_error",
                     "default", ENV)
    check("...a system notification's: theirs", "/system?" in url, url)


def run_wants_rtsp_tests():
    print("Which cameras need the FFmpeg plugin")
    rtsp = {"snapshot": "rtsp://c/1", "stream": "rtsp://c/1"}
    pic = {"snapshot": "http://c/s.jpg", "stream": "/webcam"}
    mixed = {"snapshot": "http://c/s.jpg", "stream": "rtsp://c/1"}

    def wants(cams, **kw):
        return st.wants_rtsp(dict(fresh(), **kw), st.Env(cameras=cams))
    check("one with nothing but RTSP", wants({"a": rtsp}))
    check("...not one with pictures and a live view", not wants({"a": pic},
                                                                camera="a"))
    check("the printer's camera, live by RTSP only",
          wants({"a": mixed}, camera="a") and not wants({"a": mixed}))
    also = {"a": pic, "a (RTSP)": dict(rtsp, also="rtsp")}
    check("an RTSP stream only on offer: no", not wants(also, camera="a"))
    check("...chosen for the printer or a notification: yes",
          wants(also, camera="a (RTSP)")
          and wants(also, templates={"complete": {"camera": "a (RTSP)"}})
          and wants(also, custom=[{"camera": "a (RTSP)"}]))


def _put(path, data):
    with open(path, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode())


def _get(path):
    with open(path, "rb") as f:
        return f.read()


def _full(d):
    """A Store with two destinations with tokens and an incoming webhook,
    saved in folder d."""
    os.makedirs(d, exist_ok=True)
    store = st.Store(d, d, "U1")
    s = st.validate({"enabled": True, "destinations": [
        {"id": "d1", "type": "ntfy", "name": "Phone",
         "server": "https://ntfy.example.com", "auth": "token",
         "secret": "tk_one1"},
        {"id": "d2", "type": "webhook", "name": "Hook",
         "webhook_url": "https://example.com/hook"}],
        "dest_channels": {"d1": "topic1"}}, fresh(), ENV)
    s["hooks"] = [{"name": "ha", "key": "k" * 40}]
    store.save(s)
    return store


class unreadable:
    """A file that can't be opened for a moment (reading only)."""

    def __init__(self, path, error=24):
        self.path, self.error = path, error

    def __enter__(self):
        import builtins
        self.real = builtins.open

        def fake(file, mode="r", *a, **k):
            if file == self.path and "r" in mode:
                raise OSError(self.error, "Too many open files", file)
            return self.real(file, mode, *a, **k)
        builtins.open = fake

    def __exit__(self, *_):
        import builtins
        builtins.open = self.real


def run_damaged_secrets_tests():
    print("A damaged secrets file keeps what can be read")

    def secrets_of(s):
        return ({d["id"]: d["secret"] or d["webhook_url"]
                 for d in s["destinations"]}, len(s["hooks"]))
    whole = ({"d1": "tk_one1", "d2": "https://example.com/hook"}, 1)
    odd = {
        "a stray line of text": lambda b: b.replace(
            b"d2.", b"what is this\nd2.", 1),
        "an indented stray line": lambda b: b.replace(
            b"d2.", b"   what is this\nd2.", 1),
        "text above [pushraker]": lambda b: b"my tokens\n" + b,
        "a byte-order mark": lambda b: b"\xef\xbb\xbf" + b,
        "Windows' UTF-16": lambda b: b.decode().encode("utf-16"),
        "Windows' line ends": lambda b: b.replace(b"\n", b"\r\n"),
        "NUL bytes at its end": lambda b: b + b"\0" * 300,
        "NUL bytes on its last line": lambda b: b.rstrip() + b"\0" * 9,
        "a byte that isn't UTF-8": lambda b: b"# \xb0\n" + b}
    for name, damage in odd.items():
        for shared in (False, True):
            with tempfile.TemporaryDirectory() as d:
                store = _full(d)
                path = store.secrets_path
                if shared:
                    s = store.load()
                    store = st.DestinationStore(os.path.join(d, "all"))
                    store.save(s["destinations"])
                    path = store.secrets_path
                _put(path, damage(_get(path)))
                got = store.load()
                if shared:
                    store.save(got)
                    ok = secrets_of({"destinations": got, "hooks": [1]}) \
                        == secrets_of({"destinations": store.load(),
                                       "hooks": [1]}) == whole
                else:
                    store.save(got)
                    ok = secrets_of(got) == secrets_of(store.load()) == whole
                check(f"{name}: every token read, and there after a save"
                      + (" (standalone's shared file)" if shared else ""),
                      ok, got)
    with tempfile.TemporaryDirectory() as d:
        store = _full(d)
        cut = _get(store.secrets_path)
        cut = cut[:cut.index(b"k" * 40) + 10]
        _put(store.secrets_path, cut)
        store = st.Store(d, d, "U1")
        s = store.load()
        check("cut mid-line: what is before the cut", secrets_of(s)
              == (whole[0], 0), secrets_of(s))
        # Nothing at all can be read: kept in a copy, never deleted
        _put(store.secrets_path, "d1.secret tk_one1 and the rest\n")
        os.chmod(store.secrets_path, 0o600)
        s = store.load()
        store.save(s)
        copy = store.secrets_path + ".unread"
        check("one nothing can be read of: a copy stays beside it, with its "
              "permissions", _get(copy).startswith(b"d1.secret tk_one1")
              and os.stat(copy).st_mode & 0o777 == 0o600
              and copy in store.copies(), store.copies())
        _put(store.secrets_path, "something else\n")
        store.save(store.load())
        check("...a second one: its own copy, the first as it was",
              _get(copy).startswith(b"d1.secret")
              and _get(copy + "-2") == b"something else\n")
    check("a list of webhooks cut short: the ones before the cut",
          st.clean_hooks(json.dumps([{"name": "a", "key": "x" * 40},
                                     {"name": "b", "key": "y" * 40}])[:-20])
          == [{"name": "a", "key": "x" * 40}])


def run_read_error_tests():
    print("A settings file that can't be read for a moment")
    for which in ("settings_path", "secrets_path"):
        with tempfile.TemporaryDirectory() as d:
            store = _full(d)
            good = store.load()
            before = (_get(store.settings_path), _get(store.secrets_path))
            with unreadable(getattr(store, which)):
                try:
                    got = store.load()
                except OSError as e:
                    got = e
                check(f"{which}: an error, never a new install's settings",
                      isinstance(got, OSError) and got.errno == 24, got)
                check("...read again at the next look", store.changed())
                try:
                    st.Store(d, d, "U1").save(fresh())
                    saved = True
                except OSError:
                    saved = False
                check("...a save meanwhile writes nothing", not saved)
            try:
                store.save(fresh())
                saved = True
            except OSError:
                saved = False
            check("...nor one by whoever couldn't read them",
                  not saved and before == (_get(store.settings_path),
                                           _get(store.secrets_path)))
            check("...and once it can be read, all is as it was",
                  store.load() == good and not store.changed())
            store.save(good)
    with tempfile.TemporaryDirectory() as d:
        shared = st.DestinationStore(d)
        shared.save(_full(os.path.join(d, "p")).load()["destinations"])
        own = os.path.join(d, "own")
        store = st.Store(own, own, "U1", shared=shared)
        with unreadable(shared.settings_path):
            try:
                store.load()
                ok = False
            except OSError:
                ok = store.changed()
        check("the shared destinations' file the same", ok)
        check("a printer with no file yet is a new install",
              len(store.load()["destinations"]) == 2 and not store.changed())


def run_shared_lookup_tests():
    print("Two printers, one bot: the chat found for one of them stays")
    find = st.telegram_find_chat
    st.telegram_find_chat = lambda v: "" if v["telegram_chat"] else (
        v.update(telegram_chat="42") or "Telegram chat found")
    try:
        with tempfile.TemporaryDirectory() as d:
            shared = st.DestinationStore(d)
            bot = dict(st.new_destination("telegram", "tg", "Bot"),
                       secret="123456:" + "a" * 35, secret_for="telegram")
            shared.save([bot])
            stores = [st.Store(os.path.join(d, n), os.path.join(d, n), n,
                               shared=shared) for n in ("One", "Two")]
            for name, store in zip(("One", "Two"), stores):
                s = dict(st.defaults(name), enabled=True,
                         destinations=[dict(bot)], dest_channels={
                             "tg": "" if name == "One" else "77"})
                said = st.dest_lookups(s)
                store.save(s)
                check(f"{name}: looked up only where it is empty", said == (
                    {"tg": ("42", "Telegram chat found")}
                    if name == "One" else {}), said)
            got = [st.view(s, s["destinations"][0])["telegram_chat"]
                   for s in [store.load() for store in stores]]
            check("each has its own after both were saved",
                  got == ["42", "77"], got)
    finally:
        st.telegram_find_chat = find


def run_shared_disk_full_tests():
    print("The shared destinations' files: both written, or neither")
    with tempfile.TemporaryDirectory() as d:
        shared = st.DestinationStore(d)
        shared.save(_full(os.path.join(d, "p")).load()["destinations"])
        was = shared.load()
        write = st.Store._write

        def full(path, text, mode):
            if path == shared.settings_path:
                raise OSError(28, "No space left on device")
            return write(path, text, mode)
        st.Store._write = staticmethod(full)
        try:
            shared.save([dict(was[0], server="https://other.example.com",
                              secret_for="ntfy|other.example.com")])
            failed = False
        except OSError:
            failed = True
        finally:
            st.Store._write = staticmethod(write)
        check("the second write failing: every token still there",
              failed and shared.load() == was, shared.load())


def run_comment_tests():
    print("Comments after a value, and other ways to write one")
    doc = open(os.path.join(HERE, "..", "docs", "configuration-file.md"),
               encoding="utf-8").read()
    example = doc.split("## An example")[1].split("```ini\n")[1].split("```")[0]
    with tempfile.TemporaryDirectory() as d:
        store = st.Store(d, d, "Printer")
        _put(store.settings_path, example)
        s = store.load()
        got = {k: s[k] for k in ("enabled", "remote_host", "camera", "name",
                                 "driver_temp", "update_times", "console",
                                 "update_ignore", "time_left", "countdown",
                                 "mainsail_link", "update_days")}
        check("the documented example reads as it says", got == {
            "enabled": True, "remote_host": "100.64.0.10", "camera": "case",
            "name": "U1", "driver_temp": 105, "update_times": "09:00",
            "console": "all", "update_ignore": "", "time_left": "",
            "countdown": 3, "mainsail_link": "hidden",
            "update_days": "daily"}, got)
        check("...both destinations, their channels and the buttons",
              [(x["id"], x["type"], x["enabled"]) for x in s["destinations"]]
              == [("push", "ntfy", True), ("d2", "email", True)]
              and s["dest_channels"]["push"] == "u1-printer"
              and s["buttons"]["custom"][0]["name"] == "Bed camera", s)
        store.save(s)
        again = store.load()
        check("...and is the same after a save",
              again["destinations"] == s["destinations"]
              and {k: again[k] for k in got} == got)

    def read(body, section="[pushraker]\n"):
        with tempfile.TemporaryDirectory() as d:
            store = st.Store(d, d, "Printer")
            _put(store.settings_path, section + body)
            return store.load()
    for word in ("yes", "on", "1", "True", "true   # on", "YES # x"):
        s = read(f"history_enabled: {word}\nenabled: {word}\n")
        check(f"yes or no: {word!r} is yes",
              s["history_enabled"] and s["enabled"])
    for word in ("no", "off", "0", "false", "false # true", ""):
        check(f"yes or no: {word!r} is no",
              not read(f"enabled: {word}\n")["enabled"])
    # What a file really has reads as it did
    texts = {"complete_title": "Print #{{ job.id }} # done",
             "complete_contents": "#1  # not a comment",
             "complete_camera": "Cam # 2", "camera": "Bed #1",
             "name": "Voron #2", "printer_url": "http://10.0.0.2/#/dash"}
    s = read("".join(f"{k}: {v}\n" for k, v in texts.items()))
    t = s["templates"]["complete"]
    check("a # in a title, a text, a camera's name, a link's fragment",
          [t["title"], t["contents"], t["camera"], s["camera"], s["name"],
           s["printer_url"]] == list(texts.values()), (t, s["camera"]))
    s = read("title: Colour #ff0000 # red\ncontents: a  # b\n"
             "when: 1 > 0\ncamera: Cam #1\nimage: none  # no picture\n"
             "repeat: 15  # minutes\ncard: no\n",
             "[pushraker custom one]\n")["custom"][0]
    check("a custom notification: its texts whole, its settings without "
          "their comments",
          (s["title"], s["contents"], s["camera"], s["image"],
           s["repeat_minutes"], s["card"]) == (
              "Colour #ff0000 # red", "a  # b", "Cam #1", "none", 15, False),
          s)
    s = read("type: email\nemail_to: a@b.com, #c@d.com   # me\n"
             "email_username: #bob\nemail_port: 465  # SSL\n",
             "[pushraker destination d1]\n")["destinations"][0]
    check("an address and a user that start with a #",
          (s["email_to"], s["email_username"], s["email_port"])
          == ("a@b.com, #c@d.com", "#bob", 465), s)
    s = read('dest_channels: {"d1": "a # b"}   # topics\n'
             "started: on, high, no_email, to=d1  # phone\n"
             "started_limit: 5  # minutes\n")
    check("JSON with a comment after it, a notification's line, its limit",
          s["dest_channels"] == {"d1": "a # b"}
          and s["rows"]["started"]["to"] == ["d1"]
          and s["templates"]["started"]["limit"] == 5, s["dest_channels"])
    # Every camera's name Moonraker can have, but for a comment's own shape
    names = ["Cam #1", "#1 cam", "a#b", "Cam # 2", "\u0432\u0438\u0434\u0435\u043e #1"]
    check("cameras by those names", [read(f"camera: {n}\n")["camera"]
                                     for n in names] == names)
    for bad in ("\u00b2", "9" * 5000, "\u0663"):
        s = read(f"title: x\nrepeat: {bad}\n", "[pushraker custom one]\n")
        check(f"repeat: {bad[:3]!r}: the settings load", len(s["custom"])
              + len(s["custom_kept"]) == 1)
        try:
            st.validate({"progress_values": f"{bad},50,75"}, fresh(), ENV)
        except st.ConfigError:
            pass


def run_kept_destination_tests():
    print("A destination that can't be loaded stays in the file")

    def spoil(path, old, new):
        text = _get(path).decode()
        assert old in text
        _put(path, text.replace(old, new, 1))
    for shared in (False, True):
        with tempfile.TemporaryDirectory() as d:
            store = _full(d)
            full = store.load()
            if shared:
                store = st.DestinationStore(os.path.join(d, "all"))
                store.save(full["destinations"])

            def dests():
                got = store.load()
                return got if shared else got["destinations"]

            def save(ds, forget=False):
                if shared:
                    store.save(ds, forget)
                    return
                s = dict(store.load(), enabled=False)
                data = {"destinations": ds}
                if forget:
                    data["destinations_kept"] = []
                store.save(st.validate(data, s, ENV))
            where = " (shared)" if shared else ""
            spoil(store.settings_path, "type: ntfy", "type: Ntfy")
            check("type: Ntfy is ntfy" + where, [
                (x["type"], x["secret"]) for x in dests()][0]
                == ("ntfy", "tk_one1"))
            save(dests())
            spoil(store.settings_path, "type: ntfy", "type: ntfyy")
            left = dests()
            check("an unknown type: not loaded" + where,
                  [x["id"] for x in left] == ["d2"])
            save(left)
            save(dests())
            text = _get(store.settings_path).decode()
            check("...in the file after two saves, once, with its token"
                  + where, text.count("type: ntfyy") == 1
                  and "server: https://ntfy.example.com" in text
                  and b"tk_one1" in _get(store.secrets_path), text[-900:])
            # A new one that gets its id
            save(dests() + [dict(st.new_destination("ntfy", "d1", "New"),
                                 server="https://n.example.com")])
            got = {x["id"]: x for x in dests()}
            check("...one added with its id: both there, neither mixed"
                  + where, got["d1"]["name"] == "New"
                  and not got["d1"]["secret"]
                  and b"type: ntfyy" in _get(store.settings_path)
                  and b"tk_one1" in _get(store.secrets_path), got)
            save([x for x in dests() if x["id"] != "d1"])
            spoil(store.settings_path, "destination d1x]",
                  "destination d1]")
            spoil(store.settings_path, "type: ntfyy", "type: ntfy")
            spoil(store.secrets_path, "d1x.secret ", "d1.secret ")
            check("...corrected by hand: back, with its token" + where,
                  "tk_one1" in [x["secret"] for x in dests()], dests())
            spoil(store.settings_path, "type: ntfy", "type: ntfyy")
            save([], forget=True)
            check("...a reset of the destinations takes it too" + where,
                  b"ntfyy" not in _get(store.settings_path)
                  and not (os.path.exists(store.secrets_path)
                           and b"tk_one1" in _get(store.secrets_path)))
    with tempfile.TemporaryDirectory() as d:
        store = _full(d)
        with open(store.settings_path, "a") as f:
            f.write("\n[pushraker something_newer]\nx: 1\n")
        store.save(store.load())
        check("a section of a newer Pushraker stays too",
              b"[pushraker something_newer]\nx: 1" in _get(
                  store.settings_path))
        many = "".join(f"\n[pushraker custom c{i}]\nnotification: on\n"
                       f"when: {'1' if i % 2 else '1 >>> 2'}\ntitle: t{i}\n"
                       for i in range(60))
        with open(store.settings_path, "a") as f:
            f.write(many + "\n[pushraker custom C1]\ntitle: twin\n")
        store.save(store.load())
        store.save(store.load())
        text = _get(store.settings_path).decode()
        check("custom notifications: more than there may be, broken ones, a "
              "name twice: every one still in the file",
              all(text.count(f"title: t{i}\n") == 1 for i in range(60))
              and text.count("title: twin") == 1)


def run_going_back_tests():
    print("The copy to go back to an older version")
    with tempfile.TemporaryDirectory() as d:
        store = _full(d)
        check("a new install makes none", store.copies() == [])
        old = _get(store.settings_path).replace(b"format: 3\n",
                                                b"format: 1\n")
        _put(store.settings_path, old)
        os.chmod(store.settings_path, 0o640)
        secrets = _get(store.secrets_path)
        s = store.load()
        check("reading makes none", store.copies() == [])
        store.save(dict(s, driver_temp=99))
        a = store.settings_path + ".before-upgrade"
        b = store.secrets_path + ".before-upgrade"
        check("the first save: both files as they were, same permissions",
              store.copies() == [a, b] and _get(a) == old
              and _get(b) == secrets
              and os.stat(a).st_mode & 0o777 == 0o640
              and os.stat(b).st_mode & 0o777 == 0o600, store.copies())
        _put(store.settings_path, old.replace(b"name: U1", b"name: U2"))
        store.save(dict(store.load(), driver_temp=98))
        check("never written over", _get(a) == old and _get(b) == secrets)
    with tempfile.TemporaryDirectory() as d:
        store = _full(d)
        s = store.load()
        old = _get(store.settings_path).replace(b"format: 3\n", b"")
        _put(store.settings_path, old)
        copy, st._keep_copy = st._keep_copy, None
        try:
            store.save(s)
            ok = False
        except TypeError:
            ok = _get(store.settings_path) == old
        finally:
            st._keep_copy = copy
        check("the copy can't be made: nothing is written", ok)
    sys.path.insert(0, os.path.join(HERE, "..", "harnesses", "moonraker"))
    with open(os.path.join(HERE, "..", "harnesses", "moonraker",
                           "diagnostics.py"), encoding="utf-8") as f:
        ext = re.search(r"CONFIG_EXT = \((.*?)\)", f.read()).group(1)
    check("a diagnostics file takes neither copy", not any(
        x.endswith(tuple(re.findall(r'"(.*?)"', ext)))
        for x in (st.BEFORE_UPGRADE, st.UNREAD, st.UNREAD + "-2")))


def run_two_pages_tests():
    print("Two pages open: what the other one added stays")

    def dest(i, name, **kw):
        return dict({"id": i, "type": "ntfy", "name": name, "enabled": True,
                     "server": "https://ntfy.example.com"}, **kw)

    def custom(name, **kw):
        return dict(st.CUSTOM_DEFAULT, name=name, when="1", title=name, **kw)
    base = st.validate({
        "enabled": True, "destinations": [dest("d1", "Phone"),
                                          dest("d3", "Tablet")],
        "dest_channels": {"d1": "one", "d3": "three"},
        "rows": {"started": {"to": ["d1"]}, "paused": {"to": ["d3"]}},
        "custom": [custom("a", to=["d1"]), custom("b", to=["d1"])]},
        fresh(), ENV)

    def page(s):
        """What a page opened on these settings sends."""
        p = {"destinations": [dest(d["id"], d["name"])
                                 for d in s["destinations"]],
                "dest_channels": dict(s["dest_channels"]),
                "system_channels": dict(s["system_channels"]),
                "rows": {r: {"to": st.row_to(s, s["rows"][r], r)}
                         for r in st.ROW_IDS},
                "custom": json.loads(json.dumps(s["custom"])),
                "name": s["name"], "report_interval": s["report_interval"],
                "buttons": json.loads(json.dumps(s["buttons"])),
                "templates": {k: s["templates"].get(k)
                              for k in ("complete", "started")}}
        p["page"] = {"was": json.loads(json.dumps(p)),
                     "loaded": st.shown(s)}
        return p
    one, two = page(base), page(base)
    two["destinations"].append(dest("dx7", "Watch", auth="token",
                                    secret="tk_new"))
    two["dest_channels"]["dx7"] = "watch"
    two["system_channels"]["dx7"] = "watch-system"
    two["rows"]["started"]["to"].append("dx7")
    two["custom"][0]["to"].append("dx7")
    two["custom"].append(custom("c", to=["dx7"]))
    now = st.validate(two, base, ENV)
    got = st.validate(dict(one, driver_temp=88), now, ENV)
    ids = {d["id"]: d for d in got["destinations"]}
    check("a destination added on the other page: kept, with its token",
          sorted(ids) == ["d1", "d3", "dx7"]
          and ids["dx7"]["secret"] == "tk_new" and got["driver_temp"] == 88,
          sorted(ids))
    check("...its topics, and what goes to it",
          got["dest_channels"]["dx7"] == "watch"
          and got["system_channels"]["dx7"] == "watch-system"
          and got["rows"]["started"]["to"] == ["d1", "dx7"]
          and got["rows"]["paused"]["to"] == ["d3"],
          got["rows"]["started"])
    check("...a custom notification added there, and one's destinations",
          [(c["name"], c["to"]) for c in got["custom"]]
          == [("a", ["d1", "dx7"]), ("b", ["d1"]), ("c", ["dx7"])],
          [(c["name"], c["to"]) for c in got["custom"]])
    gone = json.loads(json.dumps(one))
    gone["destinations"].pop(0)
    gone["custom"].pop(0)
    got = st.validate(gone, now, ENV)
    check("what this page removed is gone",
          [d["id"] for d in got["destinations"]] == ["d3", "dx7"]
          and [c["name"] for c in got["custom"]] == ["b", "c"], got["custom"])
    old = json.loads(json.dumps(one))
    old.pop("page")
    got = st.validate(old, now, ENV)
    check("a page or program that doesn't say what it knew: as before",
          [d["id"] for d in got["destinations"]] == ["d1", "d3"]
          and [c["name"] for c in got["custom"]] == ["a", "b"])
    mine = json.loads(json.dumps(one))
    mine["destinations"].append(dest("dq2", "watch"))
    mine["custom"].append(custom("C", contents="mine"))
    got = st.validate(mine, now, ENV)
    check("the same names given on both: all there, none refused",
          [d["name"] for d in got["destinations"]]
          == ["Phone", "Tablet", "watch 2", "Watch"]
          and [c["name"] for c in got["custom"]] == ["a", "b", "C_2", "c"],
          ([d["name"] for d in got["destinations"]],
           [c["name"] for c in got["custom"]]))
    again = json.loads(json.dumps(two))
    got = st.validate(again, now, ENV)
    check("the same save sent again (its answer was lost): nothing twice",
          len(got["destinations"]) == 3 and len(got["custom"]) == 3)
    # The page was drawn again after a save (it knows the new one), but
    # another printer's part of it is from before
    late = page(now)
    late["page"]["was"] = dict(one["page"]["was"], destinations=late[
        "page"]["was"]["destinations"])
    late["page"]["loaded"] = dict(one["page"]["loaded"], destinations=late[
        "page"]["loaded"]["destinations"])
    late["rows"]["started"]["to"] = ["d1"]
    late["dest_channels"].pop("dx7")
    late["custom"] = json.loads(json.dumps(one["custom"]))
    got = st.validate(late, now, ENV)
    check("a printer's page from before: what goes to the new one there "
          "stays", got["rows"]["started"]["to"] == ["d1", "dx7"]
          and got["dest_channels"]["dx7"] == "watch", got["rows"]["started"])
    late = page(now)
    late["rows"]["started"]["to"] = ["d1"]
    check("...taken off on a page that knew it: off", st.validate(
        late, now, ENV)["rows"]["started"]["to"] == ["d1"])
    uni = {"rows": {"pushraker_error": {"to": ["d1"]}}, "page": {
        "was": dict(one["page"]["was"], system_channels={}),
        "loaded": one["page"]["loaded"]},
        "system_channels": {"d1": "sys"}}
    both = json.loads(json.dumps(now))
    both["rows"]["pushraker_error"]["to"] = ["d1", "dx7"]
    got = st.validate(uni, both, ENV)
    check("the System notifications on their own the same",
          got["rows"]["pushraker_error"]["to"] == ["d1", "dx7"]
          and got["system_channels"]["dx7"] == "watch-system"
          and len(got["destinations"]) == 3)
    for odd in ("x", [], {"was": 5}, {"was": {}}, None,
                {"was": {"destinations": 5, "rows": [1], "custom": {}},
                 "loaded": {"rows": 3, "custom": "x", "buttons": []}}):
        got = st.validate(dict(one, page=odd), now, ENV)
        check(f"page: {str(odd)[:30]}: as before",
              len(got["destinations"]) == 2)
    # What was changed on the other page, and not touched on this one
    elsewhere = page(base)
    elsewhere.update(name="New name", report_interval=60)
    elsewhere["rows"]["started"].update(priority="max", to=["d1", "d3"])
    elsewhere["rows"]["paused"]["to"] = []
    elsewhere["destinations"][0].update(name="Pixel", enabled=False)
    elsewhere["dest_channels"]["d3"] = "three-b"
    elsewhere["custom"][0]["title"] = "Edited"
    elsewhere["templates"]["complete"] = {"title": "Theirs"}
    elsewhere["buttons"].update(custom=[
        {"id": "c1", "name": "Bed", "url": "http://10.0.0.2/"}],
        urls={"ui": ":81/"})
    now = st.validate(elsewhere, base, ENV)
    mine = page(base)
    mine.update(report_interval=45)
    mine["rows"]["started"]["to"] = []
    mine["destinations"][0]["server"] = "https://other.example.com"
    mine["dest_channels"]["d1"] = "one-b"
    mine["custom"][1]["title"] = "Mine"
    mine["templates"]["started"] = {"title": "Mine"}
    mine["buttons"]["slots"][2] = {"kind": "none"}
    got = st.validate(mine, now, ENV)
    d1, d3 = got["destinations"]
    check("a setting changed there and not here stays as it is there; one "
          "changed here is this page's",
          got["name"] == "New name" and got["report_interval"] == 45
          and got["dest_channels"] == {"d1": "one-b", "d3": "three-b"}
          and (d1["name"], d1["enabled"], d1["server"])
          == ("Pixel", False, "https://other.example.com"),
          (got["name"], got["dest_channels"], d1["name"]))
    check("...a notification: its priority there, where it goes from both",
          got["rows"]["started"]["priority"] == "max"
          and got["rows"]["started"]["to"] == ["d3"]
          and got["rows"]["paused"]["to"] == [], got["rows"]["started"])
    check("...custom notifications, templates and buttons, each its own",
          [c["title"] for c in got["custom"]] == ["Edited", "Mine"]
          and got["templates"]["complete"]["title"] == "Theirs"
          and got["templates"]["started"]["title"] == "Mine"
          and [c["name"] for c in got["buttons"]["custom"]] == ["Bed"]
          and got["buttons"]["urls"]["ui"] == ":81/"
          and got["buttons"]["slots"][2] == {"kind": "none"},
          (got["templates"], got["buttons"]))
    same = page(base)
    check("with nothing changed elsewhere: as without it",
          st.validate(same, base, ENV) == st.validate(
              {k: v for k, v in same.items() if k != "page"}, base, ENV))


def run_last_review_tests():
    print("Settings files, the last review")
    with tempfile.TemporaryDirectory() as d:
        store = _full(d)
        _put(store.settings_path, _get(store.settings_path).replace(
            b"[pushraker destination d1]", b"[pushraker destination d1"))
        for _ in range(3):
            store.save(store.load())
        check("a destination's section damaged: its token is still in a "
              "copy after several saves",
              b"tk_one1" in _get(store.secrets_path + ".unread")
              and b"destination d1\n" in _get(store.settings_path
                                              + ".unread"),
              store.copies())
    with tempfile.TemporaryDirectory() as d:
        store = _full(d)
        _put(store.settings_path, _get(store.settings_path).replace(
            b"format: 3\n", b""))
        os.chmod(store.secrets_path, 0o644)
        store.save(store.load())
        os.chmod(store.secrets_path, 0o644)
        _put(store.secrets_path, _get(store.secrets_path) + b"odd line\n")
        store.save(store.load())
        modes = {f: oct(os.stat(f).st_mode & 0o777) for f in store.copies()
                 if ".secrets" in f}
        check("a copy of the secrets is only its owner's to read, whatever "
              "the file was", len(modes) == 2
              and set(modes.values()) == {"0o600"}, modes)
    names = ["Cam  # 2", "# 1", "#", "#1", "Cam #2", "Cam # 2", "a  #b",
             '"x"', '"Cam  # 2"', "none here", "\u043e  # 1", "a\\b  # c"]
    with tempfile.TemporaryDirectory() as d:
        store = st.Store(d, d, "U1")
        back = []
        for n in names:
            s = fresh()
            s["camera"] = n
            s["templates"] = {"complete": {"camera": n}}
            s["custom"] = [dict(st.CUSTOM_DEFAULT, name="c", when="1",
                                camera=n)]
            store.save(s)
            got = store.load()
            back.append((got["camera"], got["templates"]["complete"][
                "camera"], got["custom"][0]["camera"]))
        check("every camera's name comes back as it was, everywhere",
              back == [(n, n, n) for n in names],
              [b for b, n in zip(back, names) if b != (n, n, n)])
        _put(store.settings_path, '[pushraker]\ncamera: "x"\n')
        check("a name in quotes in a file from before: as it was",
              store.load()["camera"] == '"x"')
        _put(store.settings_path, "[pushraker]\n\n[pushraker custom Foo]\n"
             "notification: on\nwhen: 1\ntitle: A\n\n[pushraker custom foo]"
             "\nnotification: on\nwhen: 1\ntitle: B\n")
        for _ in range(3):
            store.save(store.load())
        s = store.load()
        check("a custom notification there twice: the second never turns "
              "itself on, and stays in the file",
              [c["title"] for c in s["custom"]] == ["A"]
              and [k["items"]["title"] for k in s["custom_kept"]] == ["B"],
              (s["custom"], s["custom_kept"]))
        s["custom"] = []
        store.save(s)
        check("...nor when the first is deleted",
              store.load()["custom"] == [])

    # Removed on another page since this one was opened
    def dest(i, **kw):
        return dict({"id": i, "type": "ntfy", "name": i,
                     "server": "https://ntfy.example.com"}, **kw)

    def custom(name):
        return dict(st.CUSTOM_DEFAULT, name=name, when="1", title=name,
                    to=["d1"])
    now = st.validate({"enabled": True, "destinations": [dest("d2")],
                       "custom": [custom("a")]}, fresh(), ENV)
    mine = {"enabled": True, "destinations": [dest("d1"), dest("d2"),
                                              dest("n1")],
            "rows": {"started": {"to": ["d1", "d2", "n1"]}},
            "dest_channels": {"d1": "one"},
            "custom": [custom("a"), custom("z"), custom("made")],
            "page": {"was": {
                "enabled": True, "destinations": [dest("d1"), dest("d2")],
                "rows": {"started": {"to": ["d1", "d2"]}},
                "dest_channels": {"d1": "one"},
                "custom": [custom("a"), custom("z"), custom("old")]},
                "loaded": {"enabled": True, "destinations": [
                    dest("d1"), dest("d2")], "dest_channels": {"d1": "one"},
                    "custom": [custom("a"), custom("z"), custom("old")]}}}
    got = st.validate(mine, now, ENV)
    check("a destination and a custom notification removed on another "
          "page stay removed; what this page added is there",
          [d["id"] for d in got["destinations"]] == ["d2", "n1"]
          and [c["name"] for c in got["custom"]] == ["a", "made"]
          and got["rows"]["started"]["to"] == ["d2", "n1"]
          and "d1" not in got["dest_channels"], got["dest_channels"])
    empty = st.validate({"enabled": False, "destinations": []}, now, ENV)
    got = st.validate(dict(mine, destinations=[dest("d1")]), empty, ENV)
    check("...the last one: saved, with notifications off as that left it",
          got["destinations"] == [] and not got["enabled"])


def run_many_damaged_files_tests():
    print("Many damaged settings files")
    import random
    rnd = random.Random(24)
    with tempfile.TemporaryDirectory() as d:
        store = _full(d)
        s = store.load()
        s["custom"] = st.clean_custom([dict(st.CUSTOM_DEFAULT, name="one",
                                            when="1", title="T #1")])
        s["templates"] = {"complete": {"title": "Done # {{ job.file }}"}}
        store.save(s)
        conf, sec = _get(store.settings_path), _get(store.secrets_path)
        junk = [b"\0" * 7, b"\xff\xfe", b"[", b"]", b"\n[pushraker", b"#",
                b" # x", b"\n  ", b"\n", b"\r", b"=", b":", b"\xb0",
                "\u00b2".encode(), b"{", b'"', b"9" * 40]
        bad = []
        logging = __import__("logging")
        logging.disable(logging.CRITICAL)
        for n in range(500):
            a, b = conf, sec
            for _ in range(rnd.randint(1, 4)):
                which = rnd.random() < 0.7
                x = a if which else b
                i = rnd.randrange(len(x))
                how = rnd.randrange(4)
                x = x[:i] + rnd.choice(junk) + x[i:] if how < 2 else \
                    x[:i] + x[i + rnd.randint(1, 60):] if how == 2 else \
                    x[:i] + x[i:].replace(b"\n", b"", 1)
                a, b = (x, b) if which else (a, x)
            for f in store.copies():
                os.remove(f)
            _put(store.settings_path, a)
            _put(store.secrets_path, b)
            try:
                one = store.load()
                store.save(one)
                two = store.load()
                if [(x["id"], x["type"], x["secret"], x["webhook_url"])
                        for x in one["destinations"]] != [
                        (x["id"], x["type"], x["secret"], x["webhook_url"])
                        for x in two["destinations"]] or \
                        one["hooks"] != two["hooks"] or \
                        one["custom"] != two["custom"]:
                    bad.append((n, "a save changed them"))
                # A token that was in the file whole: still in one of them
                there = b"".join(_get(f) for f in [
                    store.secrets_path] + store.copies()
                    if os.path.exists(f)).replace(b"\0", b"")
                sent = {x["id"] for x in one["destinations"]}
                if "d1" not in sent and b"tk_one1" in b and \
                        b"\n[pushraker destination d1]" in a and b"tk_one1" not in there:
                    bad.append((n, "a kept destination's token lost"))
            except Exception as e:
                bad.append((n, repr(e)))
        logging.disable(logging.NOTSET)
        check("500 of them: each loads, saves, and loads the same",
              not bad, bad[:5])


def run_damaged_file_tests():
    print("A settings file a power cut left empty or cut short")
    logging = __import__("logging")
    logging.disable(logging.CRITICAL)

    def looks(store):
        store.keep_last()
        store.keep_last()

    def secrets_of(s):
        return ({x["id"]: x["secret"] or x["webhook_url"]
                 for x in s["destinations"]}, len(s["hooks"]))

    def whole(s):
        return (secrets_of(s), s["name"], s["rows"]["complete"]["priority"],
                len(s["custom"]))
    with tempfile.TemporaryDirectory() as d:
        store = _full(d)
        s = store.load()
        s["custom"] = st.clean_custom([dict(st.CUSTOM_DEFAULT, name="one",
                                            when="1", contents="a\nb")])
        s["rows"]["complete"]["priority"] = "max"
        store.save(s)
        want = whole(store.load())
        store.keep_last()
        check("the copy of the last settings that worked isn't made at the "
              "first look after a save",
              not os.path.exists(store.settings_path + st.LAST))
        store.keep_last()
        paths = (store.settings_path, store.secrets_path)
        good = {p: _get(p) for p in paths}
        check("...but at the second, the secrets' as private as they are",
              all(_get(p + st.LAST) == good[p] for p in paths) and oct(
                  os.stat(paths[1] + st.LAST).st_mode & 0o777) == "0o600")

        def tried(path, raw, keep, running):
            """What is loaded, then saved, from a damaged file."""
            for p in paths:
                _put(p, good[p])
                if keep:
                    _put(p + st.LAST, good[p])
                elif os.path.exists(p + st.LAST):
                    os.remove(p + st.LAST)
            for f in store.copies():
                if st.UNREAD in f:
                    os.remove(f)
            one = st.Store(d, d, "U1")
            if running:
                one.load()
            _put(path, raw)
            got = one.load()
            said = dict(one.damaged)
            looks(one)          # (never copies a damaged one)
            if keep and any(_get(p + st.LAST) != good[p] for p in paths):
                copied.append(os.path.basename(path))
            one.save(got)
            after = st.Store(d, d, "U1")
            left = b"".join(_get(f) for f in store.copies() + list(paths)
                            if os.path.exists(f))
            return (whole(got), said, whole(after.load()), after.damaged,
                    all(t in left for t in (b"tk_one1",)))
        bad, lost, copied, n = [], [], [], 0
        for path in paths:
            raw, name = good[path], os.path.basename(path)
            cuts = [b"", b"\0" * len(raw), raw[:9], raw[:len(raw) // 2]
                    + b"\0" * 64] + [
                raw[:i + 1] for i, c in enumerate(raw)
                if c == 10 and raw[i + 1:].strip()]
            for x in cuts:
                for keep, running in ((True, False), (False, True)):
                    n += 1
                    got = tried(path, x, keep, running)
                    if got != (want, {name: True}, want, {}, True):
                        bad.append((name, len(x), keep, running, got))
                got = tried(path, x, False, False)
                if list(got[1]) != [name] or got[1][name] or got[3] or (
                        not got[4] and path == paths[0]):
                    lost.append((name, len(x), got))
        check(f"empty, NUL bytes, cut at every line end ({n} tries): the "
              "last settings that worked, after a restart or not, said, "
              "and whole again after a save", not bad and n > 100, bad[:2])
        check("...the damaged file is never copied over that copy",
              not copied, copied[:5])
        check("...with no copy yet: said, and the tokens still there after "
              "a save", not lost, lost[:2])

        # Not damage
        for p in paths:
            _put(p, good[p])
        store = st.Store(d, d, "U1")
        store.load()
        looks(store)
        text = good[paths[0]].decode()
        _put(paths[0], (text.replace("name: ", "name: X").replace(
            "[pushraker custom one]", "[pushraker custom two]")
            + "\n[pushraker custom three]\nnotification: on\nwhen: 1\n")
            .encode())
        s = store.load()
        check("edited by hand, more after its last line too: as edited",
              not store.damaged and s["name"].startswith("X")
              and [c["name"] for c in s["custom"]] == ["two", "three"],
              (store.damaged, s["name"]))
        old = text.split("\n", 2)[2].replace(st.FILE_END + "\n", "")
        _put(paths[0], old.encode())
        s = store.load()
        check("one from an older version, without those lines: as it is",
              not store.damaged and whole(s) == want, store.damaged)
        os.remove(paths[0])
        s = store.load()
        check("deleted: a new install", not store.damaged
              and not s["enabled"] and not s["custom"], store.damaged)
        for p in paths:
            os.remove(p) if os.path.exists(p) else None
        store = st.Store(os.path.join(d, "none"), d, "U1")
        os.makedirs(os.path.join(d, "none"))
        _put(store.settings_path, b"")
        store.load()
        check("an empty file with nothing beside it: a new install",
              not store.damaged, store.damaged)

    with tempfile.TemporaryDirectory() as d:
        shared = st.DestinationStore(os.path.join(d, "all"))
        store = st.Store(d, d, "U1", shared)
        s = store.load()
        s["destinations"] = _full(tempfile.mkdtemp(dir=d)).load()[
            "destinations"]
        store.save(s)
        want = secrets_of(dict(store.load(), hooks=[1]))
        looks(store)
        _put(shared.settings_path, b"")
        store = st.Store(d, d, "U1", st.DestinationStore(
            os.path.join(d, "all")))
        s = store.load()
        check("standalone's shared destinations too", secrets_of(
            dict(s, hooks=[1])) == want and store.damage() == {
                "destinations.conf": True}, store.damage())
        shared = st.DestinationStore(os.path.join(d, "none"))
        shared.save([])
        shared.load()
        check("...none at all isn't damage", not shared.damaged)

    import errno
    with tempfile.TemporaryDirectory() as d:
        store = _full(d)
        was = _get(store.settings_path), _get(store.secrets_path)
        s = dict(store.load(), name="New")
        real = os.fsync
        for code, saved in ((errno.ENOSPC, False), (errno.EIO, False),
                            (errno.EINVAL, True)):
            def fsync(fd):
                raise OSError(code, os.strerror(code))
            os.fsync = fsync
            try:
                store.save(s)
                said = ""
            except OSError as e:
                said = str(e)
            finally:
                os.fsync = real
            now = _get(store.settings_path), _get(store.secrets_path)
            check(f"the disk answers {errno.errorcode[code]}: " + (
                "saved" if saved else "said, and the files stay"),
                (not said and b"name: New" in now[0]) if saved else (
                    said and now == was), (said, now[0][:80]))
            check("...nothing half written left behind", not [
                f for f in os.listdir(d) if f.endswith(".tmp")],
                os.listdir(d))
    logging.disable(logging.NOTSET)


def run_deep_review_tests():
    print("Custom notifications alone, # in quoted text, an ntfy port")
    s = st.validate({"enabled": True, "destinations": [
        {"id": "a1", "type": "ntfy", "name": "Phone",
         "server": "https://ntfy.example.com"},
        {"id": "w1", "type": "webhook", "name": "Hook",
         "webhook_url": "https://hook.example.com/x"}],
        "dest_channels": {"a1": "u1"},
        "rows": {r: {"to": []} for r in st.ROW_IDS},
        "custom": [{"name": "hot", "when": "true", "to": ["a1"]}]},
        fresh(), ENV)
    out = st.render_options(s, ENV)
    check("every stock notification sent nowhere: a custom one still is",
          "ntfy.example.com" in out.get("custom_hot", ""), out)
    s["custom"][0]["to"] = ["w1"]
    check("...to a webhook too",
          st.render_options(s, ENV).get("custom_hot.webhook"))
    s["custom"][0]["to"] = []
    check("...and with it nowhere either, nothing",
          st.render_options(s, ENV) == {})

    def said(**c):
        return problem_of(lambda: {"custom": st.clean_custom([dict(
            {"name": "abc", "when": "true", "title": "t"}, **c)], True)})
    bad = [x for x in (
        said(when='"fault on tool#2" in event.message'),
        said(title='{% set page = "https://wiki.example/faults#clog" %}'
                   '{{ page }}'),
        said(contents="{{ 'Print job#' ~ job.number }}")) if x]
    check("a # in quoted text is the user's own", not bad, bad)
    check("...a number still to be typed in is asked for",
          said(when="job.filament#.name == 'a#b'")
          and said(title="{{ job.filament#.name }}"))
    for port, ok in (("99999", False), ("0", False), ("8443", True)):
        d = st.validate({"destinations": [dict(
            s["destinations"][0], server="https://ntfy.example.com:" + port)
            ]}, s, ENV)["destinations"][0]
        check(f"an ntfy server's port {port}: " + (
            "fine" if ok else "marked"), (d.get("problem_field") == "server")
              != ok, d)
    odd = float("inf")
    bad = [k for k in ("layers_complete", "driver_temp", "countdown",
                       "report_interval", "filament_low_grams")
           if not problem_of(lambda: st.validate({k: odd}, s, ENV))]
    check("a number too large to be one is refused as any other",
          not bad and said(repeat="minutes", repeat_minutes=odd)
          and said(limit=odd), bad)


def run_review_25dec_tests():
    print("What is typed by hand, and what the settings file can't hold")
    mail = {"id": "e1", "type": "email", "name": "Mail",
            "email_host": "smtp.example.com", "email_from": "u@example.com",
            "email_username": "u@example.com", "email_password": "pw"}
    push = {"id": "a1", "type": "ntfy", "name": "Phone",
            "server": "https://ntfy.example.com"}
    hook = {"id": "w1", "type": "webhook", "name": "Hook",
            "webhook_url": "https://hook.example.com/x"}
    base = {"enabled": True, "destinations": [push, mail, hook],
            "dest_channels": {"a1": "u1", "e1": "a@example.com"},
            "custom": [{"name": "Hot", "when": "0", "to": []}]}
    with tempfile.TemporaryDirectory() as d:
        store = st.Store(d, d, "U1")

        def saved(data):
            store.save(st.validate(data, store.load(), ENV))
            return store.load()

        def refused(data):
            try:
                st.validate(data, store.load(), ENV)
                return ()
            except st.ConfigError as e:
                return e.dest, e.field
        s = saved(base)
        s = saved({"rows": {r: {"to": [] if r == "layer_started" else
                                st.row_to(s, s["rows"][r], r)}
                            for r in st.ROW_IDS}})
        with open(store.settings_path) as f:
            text = f.read()
        line = next(x for x in text.splitlines()
                    if x.startswith("layer_started:"))
        check("a notification that is off, its list empty",
              line.startswith("layer_started: off") and "to=," in line, line)
        text = text.replace("layer_started: off", "layer_started: on") \
            .replace("notification: off", "notification: on")
        with open(store.settings_path, "w") as f:
            f.write(text)
        s = st.usable(store.load(), ENV)[0]
        check("...set to on by hand: sent", st.row_to(
            s, s["rows"]["layer_started"], "layer_started") == ["a1", "w1"]
            and "layer_started" in st.push_rows(s, ENV),
            s["rows"]["layer_started"])
        check("...a custom one too", st.row_to(s, s["custom"][0])
              == ["a1", "w1"], s["custom"][0])
        s = saved({})
        check("...and after the next save", st.row_to(
            s, s["rows"]["layer_started"], "layer_started") == ["a1", "w1"],
            s["rows"]["layer_started"])
        s["rows"]["started"].update(enabled=True, to=[])
        check("Pushraker itself writes one that goes nowhere as off",
              any(x.startswith("started: off") for x in st.section_lines(s)))

        bad = []
        for key in st.DEST_STRING_FIELDS:
            if key == "email_check_certificate":
                continue        # (true or false is stored, whatever comes)
            kind = mail if key.startswith("email_") else push
            for text in ("a\n[pushraker]\nenabled: false", "a # b"):
                got = refused({"destinations": [dict(
                    x, **({key: text} if x is kind else {}))
                    for x in (push, mail, hook)]})
                if got != (kind["id"], key):
                    bad.append((key, text, got))
        check("a line break, or a # after a space, is refused in every "
              "field of a destination, naming it", not bad, bad)

        s = saved({"destinations": [dict(push, auth="token",
                                         secret=" tk_abc "),
                                    dict(mail, email_password="p w\u00a0 "),
                                    dict(hook, webhook_url=hook[
                                        "webhook_url"] + "\n")]})
        mem = st.validate({"destinations": [
            dict(push, auth="basic", username="bob", secret="pa ss "),
            mail, hook]}, s, ENV)
        store.save(mem)
        got = store.load()
        check("a token with a space pasted after it: without it. A password: "
              "as it was typed, and the same after a restart",
              s["destinations"][0]["secret"] == "tk_abc"
              and s["destinations"][1]["email_password"] == "p w\u00a0 "
              and s["destinations"][2]["webhook_url"] == hook["webhook_url"]
              and mem["destinations"][0]["secret"] == "pa ss "
              == got["destinations"][0]["secret"]
              and not mem["destinations"][0].get("problem"),
              (s["destinations"], mem["destinations"][0]))
        store.save(s)
        check("...an email account's too", store.load()["destinations"][1][
            "email_password"] == "p w\u00a0 ")
        d = dict(st.new_destination("mqtt", "x"), service_server="mqtt://h",
                 service_user="u", secret="old ", secret_for="mqtt|h")
        kept = dict(st.dest_secrets(d), **{"x.secret": "new"})
        st.fill_secrets([d], kept)
        check("another password typed into the file: without the old one's "
              "spaces", d["secret"] == "new", d)
        s = st.validate({"destinations": [dict(push, secret="  "), mail,
                                          hook]}, got, ENV)
        check("...only spaces: the one stored stays",
              s["destinations"][0]["secret"] == "pa ss ",
              s["destinations"][0])

        check("a new password beside a mail server that can't be kept: "
              "refused, so neither is lost", refused({"destinations": [
                  push, dict(mail, email_host="smtp.example.com #b",
                             email_password="p2"), hook]})
              == ("e1", "email_host"))
        s = saved({"destinations": [push, dict(
            mail, email_host="smtp_x", email_password="p2"), hook]})
        check("...one only wrong: kept, and its password",
              s["destinations"][1]["email_host"] == "smtp_x"
              and s["destinations"][1]["email_password"] == "p2",
              s["destinations"][1])


def run_folded_tests():
    print("Lines with a space before them in the settings file")
    text = "{{ job.file }}\n  time: {{ time.total }}\n  state: done"
    own = st._parse_ini(f"[pushraker]\nformat: 3\ncomplete_contents: {text}\n"
                        "started_contents: Hi\n  driver_temp: 99\n")[0]
    s = st.parse_section(own["pushraker"], st.defaults("U1"))
    check("a notification's text over several lines keeps them all, also "
          "when each looks like a setting",
          s["templates"]["complete"]["contents"].split("\n")
          == [x.strip() for x in text.split("\n")], s["templates"])
    check("...a real setting after a text is one", s["driver_temp"] == 99
          and s["templates"]["started"]["contents"] == "Hi", s["templates"])
    with tempfile.TemporaryDirectory() as d:
        store = st.Store(d, d, "U1")
        with open(store.settings_path, "w") as f:
            f.write("[pushraker]\nformat: 3\n[pushraker destination m1]\n"
                    "type: mqtt\nname: Broker\nservice_server: 192.0.2.9\n"
                    "  service_user: me\n  enabled: true\n")
        with open(store.secrets_path, "w") as f:
            f.write("[pushraker]\nm1.secret = pw\n"
                    "m1.secret_for = mqtt|192.0.2.9\n")
        store.save(store.load())
        got = store.load()["destinations"][0]
        check("a destination's setting with a space before it is read, and "
              "its address and password stay",
              (got["service_server"], got["service_user"], got["secret"])
              == ("192.0.2.9", "me", "pw"), got)


def run_disk_limit_tests():
    print("Disk almost full's limit typed into the settings file")
    got = {}
    for typed in ("800 MB", "5 %", "5%  # mine", "750", "", "40", "a lot"):
        s = st.parse_section(st._parse_ini(
            f"[pushraker]\nformat: 3\ndisk_limit: {typed}\n")[0]["pushraker"],
            st.defaults("U1"))
        out, fixes, _ = st.usable(s)
        got[typed] = out["disk_limit"], [f["field"] for f in fixes]
    check("as the page takes it, with its unit",
          [got[x] for x in ("800 MB", "5 %", "5%  # mine", "750", "")]
          == [("800", []), ("5%", []), ("5%", []), ("750", []), ("", [])],
          got)
    check("one that can't be used: automatic, and said so",
          got["40"] == got["a lot"] == ("", ["disk_limit"]), got)


def run_channels_of_tests():
    print("The channel the System notifications are filled in with")
    s = st.defaults("U1")
    s["destinations"] = [dict(st.new_destination("ntfy", "push"),
                              topic="from-0-4-8", server="https://n.example"),
                         st.new_destination("mqtt", "m1"),
                         st.new_destination("gotify", "g1")]
    check("a destination of 0.4.8's, whose topic is still its own: that one",
          st.channels_of(s) == {"push": "from-0-4-8"}, st.channels_of(s))
    s["dest_channels"] = {"push": "mine", "m1": "home/p"}
    check("...the printer's, once it has one",
          st.channels_of(s) == {"push": "mine", "m1": "home/p"},
          st.channels_of(s))


def run_available_later_tests():
    print("A notification the printer couldn't send, and now can")

    def lines(store):
        with open(store.settings_path) as f:
            return [ln.strip() for ln in f if ln.startswith("power_loss:")]

    def stored(to, unavailable, fmt=None, newly=()):
        """Saved from the page (every notification with its destinations)
        while the printer can't send it; read again when it can."""
        with tempfile.TemporaryDirectory() as d:
            store = st.Store(d, d, "Hi")
            store.unavailable = unavailable
            s = store.load()
            s["destinations"] = [dict(st.new_destination("ntfy", "n1"),
                                      server="https://n.example")]
            for r in s["rows"].values():
                r["to"] = ["n1"] if r["enabled"] else []
            s["rows"]["power_loss"].update(to=to, enabled=bool(to))
            store.save(s)
            still = store.load()["rows"]["power_loss"]["enabled"]
            if fmt:
                # (as a version from before format 3 wrote it)
                with open(store.settings_path) as f:
                    text = f.read()
                with open(store.settings_path, "w") as f:
                    f.write(re.sub(r"(?m), unchanged=.*$", "", text).replace(
                        f"format: {st.SETTINGS_FORMAT}", f"format: {fmt}"))
            store.unavailable, store.newly = (), newly
            s = store.load()
            r = s["rows"]["power_loss"]
            return still, r["enabled"], st.row_to(s, r, "power_loss")
    got = stored([], ("power_loss",))
    check("saved while it wasn't on the page: on, as its default, once it is",
          got == (False, True, ["n1"]), got)
    got = stored([], ())
    check("turned off on the page: stays off", got == (False, False, []), got)
    got = stored(["n1"], ("power_loss",))
    check("turned on by hand all the same: stays on", got[1:]
          == (True, ["n1"]), got)
    got = stored([], ("power_loss",), 2, ("power_loss",))
    check("from 0.5.0b2, on a printer that learned it since: on",
          got[1:] == (True, ["n1"]), got)
    got = stored([], ("power_loss",), 2)
    check("...on another printer, off is a choice", got[1:]
          == (False, []), got)


if __name__ == "__main__":
    run_available_later_tests()
    run_damaged_secrets_tests()
    run_read_error_tests()
    run_shared_lookup_tests()
    run_shared_disk_full_tests()
    run_comment_tests()
    run_kept_destination_tests()
    run_going_back_tests()
    run_two_pages_tests()
    run_channels_of_tests()
    run_disk_limit_tests()
    run_folded_tests()
    run_last_review_tests()
    run_many_damaged_files_tests()
    run_every_setting_tests()
    run_restore_whole_tests()
    run_moved_settings_tests()
    run_kept_backup_tests()
    run_unfinished_save_tests()
    run_removed_destination_tests()
    run_emptied_topic_tests()
    run_discord_down_tests()
    run_topic_used_tests()
    run_wants_rtsp_tests()
    run_review_24dec_tests()
    run_note_buttons_tests()
    run_plugin_link_tests()
    run_button_url_tests()
    run_odd_file_tests()
    run_locked_rows_tests()
    run_usable_tests()
    run_new_system_row_tests()
    run_routing_tests()
    run_backup_model_tests()
    run_restore_notes_tests()
    run_secret_guard_tests()
    run_settings_tests()
    run_partial_destination_tests()
    run_destination_tests()
    run_hidden_rows_tests()
    run_installer_tests()
    run_review2_tests()
    run_button_tests()
    run_remote_access_tests()
    run_progress_values_tests()
    run_buttons_roundtrip_tests()
    run_custom_kept_tests()
    run_address_login_tests()
    run_review_23dec_tests()
    run_review_25dec_tests()
    run_deep_review_tests()
    run_damaged_file_tests()
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
