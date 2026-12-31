#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""In a real browser (as tests/test_dest_off_page.py): email's and SMS's
"Don't check the server's certificate", which asks as soon as it is ticked.

  python3 tests/test_certificate_page.py [--shots=folder]

Needs Playwright and a Chrome or Chromium; skipped, and said so, without
them."""

import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from pages import settle  # noqa: E402
import test_import_page as I  # noqa: E402

P, Q = I.P, I.Q
check, browser, opened, shot = I.check, I.browser, I.opened, I.shot
BOX = "#nt-email-any"
STORED = """async () => (await (await fetch('/server/pushraker/config')).json()
    ).result.destinations.map(d => d.email_check_certificate)"""
# (is the window open, its title, text, buttons; which has the focus)
ASKS = """() => { const n = i => document.getElementById(i);
    const y = n('pr-danger-yes'), k = n('pr-danger-no');
    return {open: n('pr-danger').classList.contains('open'),
        title: n('pr-danger-title').textContent,
        text: n('pr-danger-text').textContent, yes: y.textContent,
        off: y.disabled, red: y.classList.contains('btn-discard'),
        keep: k.textContent, green: k.classList.contains('btn-keep'),
        focus: document.activeElement === k,
        fits: [y, k, n('pr-danger-text')].every(x => {
            const r = x.getBoundingClientRect();
            return r.left >= 0 && r.right <= innerWidth && r.top >= 0
                && r.bottom <= innerHeight; }),
        wide: document.documentElement.scrollWidth - innerWidth}; }"""
# (the warning beside a box: shown, bold, red, on the screen, on the box's line
# or below it)
WARNS = """id => { const w = document.querySelector(id + ' ~ .nt-any-warn'),
    r = w.getBoundingClientRect(), c = getComputedStyle(w), t = document
        .createElement('i'); t.style.color = 'var(--error)';
    w.appendChild(t); const red = getComputedStyle(t).color; t.remove();
    return r.width > 0 && w.textContent === '\u26a0\ufe0f Warning: may '
        + 'compromise security' && +c.fontWeight >= 700 && c.color === red
        && r.left >= 0 && r.right <= innerWidth; }"""
TEXT = ("For security, Pushraker checks that your mail server really is the "
        "one it says it is. A self-hosted mail server often uses a self-made "
        "certificate, which cannot be verified. Enable this only for "
        "self-hosted mail servers; use elsewhere can severely compromise "
        "security.")


def open_mail(pg):
    pg.evaluate("document.querySelector('[data-dest]').click()")
    settle(pg, 500)


def test_box(url, p, width, height):
    print(f"Don't check the server's certificate, {width} wide")
    b = browser(p)
    try:
        pg = opened(b, url)
        pg.set_viewport_size({"width": width, "height": height})
        settle(pg, 300)
        if not pg.evaluate("!!document.querySelector('[data-dest]')"):
            Q.add_dest(pg, "email", "Mail")
            check("Gmail, the first in the list: no box",
                  not pg.is_visible(BOX))
            pg.select_option("#nt-email-preset", "other")
            for f, x in (("host", "mail.home"), ("username", "me"),
                         ("password", "pw"), ("from", "me@example.org")):
                pg.fill("#nt-email-" + f, x)
            pg.fill("#dp-table input[data-chan-of]", "a@x.example")
            Q.save(pg)
        open_mail(pg)
        check("another server: the box, not ticked", pg.is_visible(BOX)
              and not pg.is_checked(BOX)
              and pg.evaluate(STORED) == ["true"], pg.evaluate(STORED))
        tip = pg.get_attribute("#nt-email-any-wrap .pr-info", "data-info")
        check("its ?", tip == "For self-hosted mail servers with a self-made "
              "certificate.", tip)
        pg.select_option("#nt-email-security", "none")
        check("no encryption: no box", not pg.is_visible(BOX))
        pg.select_option("#nt-email-security", "starttls")
        pg.locator(BOX).scroll_into_view_if_needed()
        shot(pg, f"certificate-box-{width}")
        for how in ("Keep Checking", "Escape", "a click outside"):
            pg.click(BOX)
            got = pg.evaluate(ASKS)
            if how == "Keep Checking":
                shot(pg, f"certificate-asks-{width}")
                check("ticked: asks at once, red behind the countdown, green "
                      "with the focus", got["open"] and got["title"]
                      == "⚠️ Don't check the server's certificate?"
                      and got["text"] == TEXT and got["yes"]
                      == "Don't Check (3)" and got["off"] and got["red"]
                      and got["keep"] == how and got["green"]
                      and got["focus"], got)
                check("...all of it on the screen", got["fits"]
                      and got["wide"] <= 0, got)
                pg.click("#pr-danger-no")
            elif how == "Escape":
                pg.keyboard.press("Escape")
            else:
                pg.mouse.click(3, 3)
            settle(pg, 200)
            check(f"{how}: not ticked", not pg.evaluate(ASKS)["open"]
                  and not pg.is_checked(BOX))
        pg.click(BOX)
        pg.wait_for_function("!document.getElementById('pr-danger-yes')"
                             ".disabled", timeout=8000)
        pg.click("#pr-danger-yes")
        settle(pg, 200)
        check("Don't Check: ticked", pg.is_checked(BOX))
        check("...with the red warning beside it", pg.evaluate(WARNS, BOX))
        shot(pg, f"certificate-ticked-{width}")
        pg.select_option("#nt-email-security", "none")
        pg.select_option("#nt-email-security", "starttls")
        check("no encryption for a moment: still ticked", pg.is_visible(BOX)
              and pg.is_checked(BOX))
        Q.save(pg)
        check("...and saved", pg.evaluate(STORED) == ["false"],
              pg.evaluate(STORED))
        pg.reload()
        settle(pg, 2500)
        open_mail(pg)
        check("opened again: ticked, nothing asked, nothing unsaved",
              pg.is_checked(BOX) and not pg.evaluate(ASKS)["open"]
              and not pg.is_visible("#pr-unsaved"))
        pg.click(BOX)
        settle(pg, 200)
        check("unticked: no warning", not pg.evaluate(WARNS, BOX))
        check("unticked: nothing asked", not pg.is_checked(BOX)
              and not pg.evaluate(ASKS)["open"])
        Q.save(pg)
        check("...and saved", pg.evaluate(STORED) == ["true"],
              pg.evaluate(STORED))
    finally:
        b.close()


# (as the page above the buttons, and the box's own text)
SAID = """() => { const b = document.getElementById('pr-dest-bad'),
    a = b.querySelector('a'), i = document.getElementById('nt-email-any'),
    m = document.getElementById(i.getAttribute('aria-describedby') || '-'),
    r = m && m.getBoundingClientRect(),
    w = document.getElementById('nt-email-any-wrap').getBoundingClientRect();
    return {above: getComputedStyle(b).display === 'none' ? ''
        : b.textContent, link: a ? a.textContent : '',
        text: m ? m.textContent : '', red: getComputedStyle(i).outlineStyle,
        under: !!r && r.top >= w.bottom - 1 && r.height > 0,
        focus: document.activeElement === i,
        seen: w.top >= 0 && w.bottom <= innerHeight,
        wide: document.documentElement.scrollWidth - innerWidth}; }"""


LINE = """() => { const b = document.querySelector('[data-dest]');
    return [b.style.getPropertyValue('--ds-line'), b.title]; }"""


def test_after_test(url, p):
    print("Send Test finds that the certificate isn't trusted")
    b = browser(p)
    try:
        pg = opened(b, url)
        said = [{}]

        def answer(route):
            route.fulfill(json={"result": {
                "ok": False, "lines": ["!! no"], "untrusted": said[0]}})
        pg.route(re.compile(r"/server/pushraker/test(\?|$)"), answer)
        open_mail(pg)
        ident = pg.get_attribute("[data-dest]", "data-dest")
        was = pg.evaluate(LINE)
        said[0] = {ident: "The certificate isn't trusted."}

        def test():
            pg.click("#ds-test")
            settle(pg, 500)
            pg.keyboard.press("Escape")
            return pg.evaluate(SAID), pg.evaluate(LINE)
        got, line = test()
        check("said at once, above the buttons and at the box", got["above"]
              == "Mail: The certificate isn't trusted." and got["text"]
              == "The certificate isn't trusted." and got["red"] == "solid",
              got)
        check("...its line in the menu red, with why", line == [
            "#e5484d", "The certificate isn't trusted."]
            and was[0] != "#e5484d", (was, line))
        said[0] = {}
        got, line = test()
        check("...and no longer once it is", got["above"] == ""
              and got["text"] == "" and got["red"] != "solid"
              and line == was, (got, line))
        check("nothing to save for it", not pg.is_visible("#pr-unsaved"))
    finally:
        b.close()


def test_untrusted(url, p, width, height):
    """The settings as the server sends them after an email that failed for
    the certificate (test_arrived.py: that it does)."""
    print(f"The certificate wasn't trusted, {width} wide")
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))
    from pushraker import settings as st

    def answer(route):
        if route.request.method != "GET":
            return route.continue_()
        r = route.fetch()
        got = r.json()
        s = dict(st.defaults("U1"), enabled=True, destinations=[
            dict(st.new_destination("email", d["id"]), **{
                k: v for k, v in d.items() if k.startswith("email_")
                or k in ("name", "enabled")})
            for d in got["result"]["destinations"]])
        st.mail_untrusted(s, got["result"]["destinations"], lambda _url: True)
        route.fulfill(response=r, json=got)
    b = browser(p)
    try:
        pg = b.new_page(viewport={"width": width, "height": height})
        pg.route(re.compile(r"/server/pushraker/config(\?|$)"), answer)
        pg.goto(url)
        settle(pg, 2500)
        got = pg.evaluate(SAID)
        text = "The mail server's certificate isn't trusted"
        check("above the buttons: the destination and why, as a link",
              got["above"].startswith("Mail: " + text)
              and "Don't check the server's certificate" in got["link"]
              and "disabled" not in got["above"], got)
        shot(pg, f"certificate-untrusted-{width}")
        pg.click("#pr-dest-bad a")
        settle(pg, 500)
        got = pg.evaluate(SAID)
        shot(pg, f"certificate-untrusted-box-{width}")
        check("the link: to the checkbox, outlined, with why under it",
              got["focus"] and got["seen"] and got["under"]
              and got["red"] == "solid" and got["text"].startswith(text)
              and got["wide"] <= 0, got)
        pg.click(BOX)
        pg.click("#pr-danger-no")
        settle(pg, 200)
        check("Keep Checking: still said", pg.evaluate(SAID)["text"] != "")
        pg.click(BOX)
        pg.wait_for_function("!document.getElementById('pr-danger-yes')"
                             ".disabled", timeout=8000)
        pg.click("#pr-danger-yes")
        settle(pg, 200)
        got = pg.evaluate(SAID)
        check("ticked: no longer at the box", got["text"] == ""
              and got["red"] != "solid", got)
    finally:
        b.close()


SMS_STORED = """async () => (await (await fetch(
    '/server/pushraker/config')).json()).result.destinations.filter(
    d => d.type === 'sms').map(d => d.service_check_certificate)"""


def test_sms(url, p, width, height):
    print(f"SMS: Don't check the server's certificate, {width} wide")
    box, b = "#nt-sv-any", browser(p)

    def open_sms(pg):
        pg.evaluate("[...document.querySelectorAll('[data-dest]')].find(x => "
                    "x.textContent.includes('Texts')).click()")
        settle(pg, 500)
    try:
        pg = opened(b, url)
        pg.set_viewport_size({"width": width, "height": height})
        settle(pg, 300)
        if not pg.evaluate(SMS_STORED):
            Q.add_dest(pg, "bark", "Phone")
            check("another service: no box", not pg.is_visible(box))
            pg.select_option("#ds-type", "sms")
            pg.fill("#ds-name", "Texts")
            for f, x in (("server", "https://api.example.com/sms"),
                         ("secret", "k"), ("key-name", "apiKey"),
                         ("to-name", "to"), ("text-name", "text")):
                pg.fill("#nt-sv-" + f, x)
            pg.fill("#dp-table input[data-chan-of]:visible >> nth=-1",
                    "+15550100004")
            Q.save(pg)
        open_sms(pg)
        check("the box, not ticked", pg.is_visible(box)
              and not pg.is_checked(box) and pg.evaluate(SMS_STORED) == [""],
              pg.evaluate(SMS_STORED))
        pg.fill("#nt-sv-server", "http://api.example.com/sms")
        check("an address without encryption: no box", not pg.is_visible(box))
        pg.fill("#nt-sv-server", "https://api.example.com/sms")
        pg.locator(box).scroll_into_view_if_needed()
        shot(pg, f"sms-certificate-box-{width}")
        pg.click(box)
        got = pg.evaluate(ASKS)
        shot(pg, f"sms-certificate-asks-{width}")
        check("ticked: asks at once, red behind the countdown, green with the "
              "focus", got["open"] and got["title"]
              == "\u26a0\ufe0f Don't check the server's certificate?"
              and "SMS provider" in got["text"] and "mail" not in got["text"]
              and got["yes"] == "Don't Check (3)" and got["off"]
              and got["red"] and got["keep"] == "Keep Checking"
              and got["green"] and got["focus"], got)
        check("...all of it on the screen", got["fits"] and got["wide"] <= 0,
              got)
        pg.click("#pr-danger-no")
        settle(pg, 200)
        check("Keep Checking: not ticked", not pg.is_checked(box))
        pg.click(box)
        pg.wait_for_function("!document.getElementById('pr-danger-yes')"
                             ".disabled", timeout=8000)
        pg.click("#pr-danger-yes")
        settle(pg, 200)
        check("Don't Check: ticked", pg.is_checked(box))
        check("...with the red warning beside it", pg.evaluate(WARNS, box))
        shot(pg, f"sms-certificate-ticked-{width}")
        Q.save(pg)
        check("...and saved", pg.evaluate(SMS_STORED) == ["false"],
              pg.evaluate(SMS_STORED))
        pg.reload()
        settle(pg, 2500)
        open_sms(pg)
        check("opened again: ticked, nothing asked, nothing unsaved",
              pg.is_checked(box) and not pg.evaluate(ASKS)["open"]
              and not pg.is_visible("#pr-unsaved"))
        pg.click(box)
        settle(pg, 200)
        check("unticked: no warning", not pg.evaluate(WARNS, box))
        check("unticked: nothing asked", not pg.is_checked(box)
              and not pg.evaluate(ASKS)["open"])
        Q.save(pg)
        check("...and saved", pg.evaluate(SMS_STORED) == [""],
              pg.evaluate(SMS_STORED))
    finally:
        b.close()


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("skipped: needs Playwright (pip install playwright)")
        P.must_run()
        return
    srv = subprocess.Popen(
        [sys.executable, os.path.join(HERE, "serve_page.py"),
         str(P.free_port())], stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, text=True)
    try:
        url = srv.stdout.readline().strip()
        if not url.startswith("http"):
            print("FAIL  the test server didn't start")
            sys.exit(1)
        with sync_playwright() as p:
            try:
                browser(p).close()
            except Exception as e:
                print(f"skipped: no Chrome or Chromium ({e})")
                P.must_run()
                return
            test_box(url, p, 1200, 900)
            test_box(url, p, 375, 667)
            test_after_test(url, p)
            test_untrusted(url, p, 1200, 900)
            test_untrusted(url, p, 375, 667)
            test_sms(url, p, 1200, 900)
            test_sms(url, p, 375, 667)
    finally:
        srv.terminate()
        srv.wait(10)


if __name__ == "__main__":
    main()
    print(f"{P._passes} passed, {P._failures} failed")
    sys.exit(1 if P._failures else 0)
