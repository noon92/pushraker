#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""In a real browser (as tests/test_page_saves.py): every form with a user
name and a password has the two on a line of their own, the user name left
(docs/design.md); on a phone the password is right under the user name.

  python3 tests/test_logins_page.py [folder for pictures]

Needs Playwright and a Chrome or Chromium; skipped, and said so, without
them."""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import test_quiet_page as Q  # noqa: E402
import test_page_saves as S  # noqa: E402
from pushraker import services  # noqa: E402

P, check, shot = Q.P, Q.check, Q.shot

# Where the two are, what else is in the form (its boxes, in the page's
# order), and where Tab goes from the user name
WHERE = """([form, user, word]) => {
    const f = document.querySelector(form);
    const at = n => { const r = n.getBoundingClientRect();
        return {left: r.left, right: r.right, top: r.top, bottom: r.bottom,
                height: r.height}; };
    const all = [...f.querySelectorAll('input, select')]
        .filter(n => n.offsetParent && n.type !== 'checkbox');
    const u = f.querySelector(user), w = f.querySelector(word);
    const show = w.parentNode.querySelector('[data-toggle]');
    const label = n => at(n.closest('label') || f.querySelector(
        `label[for="${n.id}"]`));
    return {user: at(u), word: at(w), userLabel: label(u),
        wordLabel: label(w), show: show && at(show),
        next: all.indexOf(w) - all.indexOf(u),
        before: all.slice(0, all.indexOf(u)).map(at),
        after: all.slice(all.indexOf(w) + 1).map(at),
        wide: document.documentElement.scrollWidth - innerWidth,
        types: [u.type, w.type]}; }"""


def near(a, b):
    return abs(a - b) < 1


def login(pg, name, form, user, word, picture):
    """One form, on a computer and on a phone."""
    for width, height in ((1280, 900), (375, 812)):
        pg.set_viewport_size({"width": width, "height": height})
        pg.locator(f"{form} {user}").scroll_into_view_if_needed()
        pg.wait_for_timeout(250)
        w = pg.evaluate(WHERE, [form, user, word])
        u, p = w["user"], w["word"]
        shot(pg, f"{picture}-{width}")
        if width == 1280:
            check(f"{name}: user name and password on one line, the user "
                  "name left", near(u["top"], p["top"])
                  and near(u["height"], p["height"])
                  and near(w["userLabel"]["top"], w["wordLabel"]["top"])
                  and u["right"] < p["left"], w)
        else:
            check(f"{name}, on a phone: the password right under the user "
                  "name", near(u["left"], p["left"])
                  and 0 < p["top"] - u["bottom"] < 60, w)
        check("...nothing else on their lines or between them",
              w["next"] == 1
              and all(b["bottom"] <= u["top"] for b in w["before"])
              and all(b["top"] >= p["bottom"] for b in w["after"]), w)
        check("...Show as high as its box, nothing wider than the page",
              w["wide"] <= 0 and (not w["show"] or (
                  near(w["show"]["top"], p["top"])
                  and near(w["show"]["height"], p["height"]))), w)
        check("...the password typed unseen",
              w["types"] == ["text", "password"], w["types"])
        pg.focus(f"{form} {user}")
        pg.keyboard.press("Tab")
        check("...Tab goes from the user name to the password",
              pg.evaluate("([f, w]) => document.activeElement === "
                          "document.querySelector(`${f} ${w}`)",
                          [form, word]))
    pg.set_viewport_size({"width": 1280, "height": 900})


def test_destinations(pg):
    print("Destinations")
    both = [t for t, d in services.describe().items()
            if {"service_user", "secret"} <= {f["key"] for f in d["fields"]}]
    check("(MQTT has both)", "mqtt" in both, both)
    for t in both:
        Q.add_dest(pg, t, t)
        login(pg, t, "#nt-svc", "#nt-sv-user", "#nt-sv-secret", t)
    # One with a user name alone keeps it beside its server
    Q.add_dest(pg, "signal", "signal")
    top = pg.evaluate("['nt-sv-server', 'nt-sv-user'].map(i => document"
                      ".getElementById(i).getBoundingClientRect().top)")
    check("Signal: its number beside its server, as it was",
          near(*top), top)
    shot(pg, "signal-1280")
    Q.add_dest(pg, "ntfy", "ntfy")
    pg.select_option("#nt-auth", "basic")
    login(pg, "ntfy", "#nt-ntfy", "#nt-username", "#nt-secret", "ntfy")
    Q.add_dest(pg, "email", "Email")
    for preset in ("gmail", "brevo", "other"):
        pg.select_option("#nt-email-preset", preset)
        login(pg, f"Email ({preset})", "#nt-email", "#nt-email-username",
              "#nt-email-password", f"email-{preset}")


RESTORE = """() => { Restore.open({printers: [{name: 'Voron', model: '',
        parts: ['general'], address: '10.0.0.5', connector: 'moonraker',
        way: 'user'}]}, 'backup.json', {here: [], sa: true, countdown: 0});
    }"""


def test_restore(pg):
    print("Restore: a printer added again, with a login")
    pg.evaluate(RESTORE)
    login(pg, "Restore", "#bk-map [data-muser]", "[data-user]",
          "[data-code]", "restore")
    pg.click("#bk-no")


def test_add_printer(pg):
    print("Add printer (standalone)")
    S.tab(pg, "printers")
    pg.evaluate("document.getElementById('hm-auth').open = true")
    login(pg, "Add printer", "#hm-auth", "#hm-user", "#hm-pass",
          "add-printer")


def test_general(pg):
    print("A printer's General tab (standalone), a Moonraker user")
    pg.evaluate("""() => { const me = PUSHRAKER_PRINTERS.find(
        x => x.id === PUSHRAKER_PRINTER); me.login = 'user';
        me.login_user = 'steve'; me.login_saved = true; }""")
    S.tab(pg, "general")
    pg.evaluate("""() => { ['nt-login-user-field', 'nt-login-field'].forEach(
        i => document.getElementById(i).style.display = '');
        document.getElementById('nt-login-tip').style.display = 'none'; }""")
    login(pg, "General", ".tb-panel[data-panel=general]", "#nt-login-user",
          "#nt-login", "general")


def run(p, args, tests):
    srv = subprocess.Popen([sys.executable, *args], stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, text=True)
    b = P.browser(p)
    try:
        url = srv.stdout.readline().strip()
        if not url.startswith("http"):
            check("the test server starts", False)
            return
        pg = Q.opened(b, url)
        for t in tests:
            try:
                t(pg)
            except Exception as e:
                check(f"{t.__name__}: ran to its end", False,
                      f"{type(e).__name__}: {str(e)[:600]}")
        check("no script error", not pg.errors, pg.errors)
    finally:
        b.close()
        srv.kill()
        srv.wait(10)


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("skipped: needs Playwright (pip install playwright)")
        P.must_run()
        return
    with sync_playwright() as p:
        try:
            P.browser(p).close()
        except Exception as e:
            print(f"skipped: no Chrome or Chromium ({e})")
            P.must_run()
            return
        run(p, [os.path.join(HERE, "serve_page.py"), str(P.free_port())],
            (test_destinations, test_restore))
        run(p, [os.path.join(HERE, "test_settings_page.py"), "--standalone"],
            (test_add_printer, test_general))


if __name__ == "__main__":
    main()
    print(f"\n{P._passes} passed, {P._failures} failed")
    sys.exit(1 if P._failures else 0)
