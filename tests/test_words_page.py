#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""In a real browser: what a new owner reads on the page. The harness that
was chosen stays after Test; public ntfy's topic is shown where it is used;
explanations are in a ?, not on the page; warnings are red; a clock with AM
and PM fits a phone; the default texts that were shortened.

  python3 tests/test_words_page.py [part of a test's name] [--shots=folder]

Needs Playwright and a Chrome or Chromium; skipped, and said so, without
them."""

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "src"))
SHOTS = next((a[8:] for a in sys.argv[1:] if a.startswith("--shots=")), "")
sys.argv = [a for a in sys.argv if not a.startswith("--shots=")]
import test_page_saves as S  # noqa: E402
import test_quiet_page as Q  # noqa: E402
from pushraker import defaults, i18n, old_defaults  # noqa: E402
from pushraker import settings as st  # noqa: E402

P = S.P
check = P.check
RED = "getComputedStyle(document.querySelector('#pr-error')).color"


def shot(pg, name, sel=""):
    """The part concerned, on a phone and on a computer."""
    if not SHOTS:
        return
    for width in (360, 1280):
        pg.set_viewport_size({"width": width, "height": 900})
        pg.wait_for_timeout(300)
        what = pg.locator(sel).first if sel else pg
        if sel:
            what.scroll_into_view_if_needed()
        what.screenshot(path=os.path.join(SHOTS, f"show-{name}-{width}.png"))


def test_texts():
    print("Default texts: shorter, and an unedited one follows")
    t = i18n.t
    check("no 'is', no 'carries on'", [t(f"srv.tpl.{k}") for k in (
        "calibration.idle", "calibration.waiting", "klipper_restart.ready",
        "upcoming_pause.goes_on")] == [
            "Printer idle.", "Screen waiting for you.",
            "Printer ready again.", "Print continuing."])
    was = {"calibration": ("Printer idle.", "Printer is idle."),
           "klipper_restart": ("Printer ready again.",
                               "The printer is ready again."),
           "upcoming_pause": ("Print continuing.", "The print carries on.")}
    for key, (now, before) in was.items():
        text = defaults.english(key)[1].replace(now, before).replace(
            "Screen waiting for you.", "The screen is waiting for you.")
        if key == "upcoming_pause":
            # The one of 0.5.0b1 and b2 (a pause by time came after them)
            text = re.sub(r"{% elif event\.minutes_left %}.*?(?={% else %})",
                          "", text, flags=re.S)
        check(f"{key}: the text before is known as an old default",
              text != defaults.english(key)[1] and old_defaults.old_text(
                  text) in old_defaults.OLD_TEXTS[key]["contents"])
        for mine, want in ((text, {}), (text + "\nMine", {
                "contents": text + "\nMine"})):
            _, ident, n, _ = st.notification_read({
                "pushraker_notification": 1, "kind": "stock", "id": key,
                "from": {"pushraker": "0.5.0b2", "printer": "U1"},
                "notification": {"contents": mine}})
            got = st.notification_values(st.defaults("X"), "stock", ident,
                                         n)["template"]
            check("...a file from before: " + ("edited, it stays" if want
                                               else "today's"),
                  (got or {}) == want, got)
    check("Do not disturb's ? says nothing untrue",
          "later" not in t("dnd.tip"), t("dnd.tip"))
    check("the console, for a model without a harness: no names of parts",
          "moonraker" not in t("srv.host.add.unknown", address="1.2.3.4"))


def test_clock(b, url, errors):
    print("Do not disturb: one line on a phone, with AM and PM too")
    # (the browser's own language decides)
    own = P.browser(b.playwright_, env=dict(os.environ, LANGUAGE="en_US"))
    try:
        c = own.new_context(viewport={"width": 390, "height": 844},
                            is_mobile=True, has_touch=True, locale="en-US")
        pg = c.new_page()
        pg.goto(url)
        pg.wait_for_timeout(2500)
        if pg.locator("[data-a=agree]").count():
            pg.click("[data-a=agree]")
            pg.wait_for_timeout(900)
        S.tab(pg, "dnd")
        pg.click("#dn-add")
        pg.locator(".dn-rule").nth(0).locator("[data-now='']").click()
        for width in (390, 360):
            pg.set_viewport_size({"width": width, "height": 844})
            pg.wait_for_timeout(250)
            at = pg.evaluate("""() => {
                const n = document.querySelector('.dn-time');
                const box = n.closest('.dn-rule').getBoundingClientRect();
                return [...n.children].map(x => {
                    const r = x.getBoundingClientRect();
                    return [Math.round(r.top + r.height / 2),
                            r.left >= box.left && r.right <= box.right]; }); }""")
            check(f"{width} px: one line, inside its box", len(at) == 4
                  and max(y for y, _ in at) - min(y for y, _ in at) <= 2
                  and all(x for _, x in at), at)
            if SHOTS:
                pg.locator(".dn-rule").first.screenshot(path=os.path.join(
                    SHOTS, f"show-clock-am-pm-{width}.png"))
    finally:
        own.close()


FORMS = {"ntfy": "ntfy", "pushover": "pushover", "telegram": "telegram",
         "discord_dm": "discord-dm", "discord": "discord", "email": "email",
         "webhook": "webhook"}


def test_no_help_on_page(b, url, errors):
    print("Explanations are in a ?, with their links")
    pg = S.page(b, url, errors)
    S.tab(pg, "stock")
    left = pg.evaluate("""() => [...document.querySelectorAll(
        '#nt-rows .nt-sub')].filter(x => x.offsetParent
        && !x.querySelector('input, select, button, a'))
        .map(x => x.textContent)""")
    check("Stock notifications: no line of text only", left == [], left)
    tip = pg.locator("#nt-rows tr[data-row=paused] .nt-i").first
    tip.click()
    check("...Print paused's is in its ?",
          "highest priority" in pg.inner_text(".pr-tip"))
    shot(pg, "stock-tip", "#nt-rows tr[data-row=paused]")
    pg.set_viewport_size({"width": 1280, "height": 900})
    pg.mouse.click(5, 5)
    Q.add_dest(pg, "ntfy", "One")
    for kind, form in FORMS.items():
        pg.select_option("#ds-type", kind)
        pg.wait_for_timeout(250)
        seen = pg.evaluate("""() => [...document.querySelectorAll(
            '#ds-form .nt-hint')].filter(x => x.offsetParent
            && x.id !== 'nt-provider-hint').map(x => x.textContent.trim())
            .filter(Boolean)""")
        tips = pg.locator(f"#nt-{form} [data-from]:visible")
        said = []
        for i in range(tips.count()):
            tips.nth(i).click()
            said.append(pg.inner_text(".pr-tip"))
            tips.nth(i).click()
        check(f"{kind}: no help text on the page, all of it in a ?",
              seen == [] and said and all(len(x) > 10 for x in said),
              (seen, said))
        if kind in ("telegram", "webhook", "email"):
            shot(pg, f"destination-{kind}", "#ds-form")
            pg.set_viewport_size({"width": 1280, "height": 900})
    pg.select_option("#ds-type", "telegram")
    pg.locator("#nt-telegram [data-from]:visible").first.click()
    check("a link in it can be followed", pg.locator(
        ".pr-tip a[href='https://t.me/BotFather']").is_visible())
    if SHOTS:
        pg.screenshot(path=os.path.join(SHOTS,
                                        "show-telegram-tip-1280.png"))
    pg.mouse.click(5, 5)
    pg.set_viewport_size({"width": 360, "height": 780})
    pg.wait_for_timeout(300)
    got = pg.evaluate("""() => { const i = document.querySelector(
        '#dp-table input[data-chan-of]'), c = document.createElement(
        'canvas').getContext('2d'), s = getComputedStyle(i);
        c.font = s.font; return [i.placeholder,
        c.measureText(i.placeholder).width <= i.clientWidth
        - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight)]; }""")
    check("360 px: an optional Chat ID says so, not cut off",
          got == ["optional", True], got)


def test_public_topic(b, url, errors):
    print("Public ntfy: the topic is in the box that is used")
    pg = S.page(b, url, errors)
    Q.add_dest(pg, "ntfy", "Phone")
    boxes = "[...document.querySelectorAll('#dp-table input[data-chan-of]')]"
    pg.click("#nt-use-public")
    pg.wait_for_timeout(300)
    said = pg.inner_text(".pr-modal.open")
    pg.click("#pr-modal-yes")
    pg.wait_for_timeout(300)
    got = pg.evaluate(boxes + ".map(i => i.value)")
    check("no button is named that isn't there", "Random" not in said, said)
    check("every Topic box has the same long random one", len(got) >= 2
          and len(set(got)) == 1 and len(got[0]) >= 24
          and got[0].startswith("pushraker-"), got)
    shot(pg, "public-topic", "#ds-form")


def test_reset_red(b, url, errors):
    print("Save or discard your changes first: in red")
    pg = S.page(b, url, errors)
    S.tab(pg, "backup")
    pg.evaluate("""() => { const x = document.querySelector('#nt-name');
        x.value = 'Other'; x.dispatchEvent(new Event('input',
        {bubbles: true})); }""")
    pg.click("#rs-open")
    pg.wait_for_timeout(300)
    got = pg.evaluate("[document.querySelector('#rs-status').textContent, "
                      "getComputedStyle(document.querySelector('#rs-status'))"
                      f".color === {RED}]")
    check("Reset with unsaved changes", bool(got[0]) and got[1], got)


def test_harness_stays(pg, url):
    print("Add a printer: the harness chosen stays after Test")
    S.tab(pg, "printers")
    answers = [{"found": True, "kind": "", "model": "", "harness": ""}]
    pg.route("**/api/probe*", lambda r: r.fulfill(json=answers[0]))
    pick = "[document.querySelector('#hm-harness').value, document" \
           ".querySelector('#hm-harness').selectedOptions[0].dataset.model]"

    def tested(harness):
        pg.fill("#hm-addr", "10.9.9.9")
        if harness is not None:
            pg.select_option("#hm-harness", harness)
        pg.click("#hm-test")
        pg.wait_for_timeout(500)
        return pg.evaluate(pick)
    got = tested("snapmaker_u1")
    check("a model Pushraker doesn't recognise: as chosen",
          got == ["snapmaker_u1", "Snapmaker U1"], got)
    shot(pg, "harness-stays", "#hm-harness")
    answers[0] = {"found": True, "kind": "", "model": "Creality Hi",
                  "harness": "creality"}
    got = tested("snapmaker_u1")
    check("another model found: said, and still as chosen",
          got[0] == "snapmaker_u1"
          and "Creality Hi" in pg.inner_text("#hm-found"), got)
    got = tested("")
    check("Detect automatically: what was found", got[0] == "creality", got)
    pg.select_option("#hm-harness", "snapmaker_u1")
    answers[0] = {"found": True, "kind": "bambu", "model": "Bambu Lab A1",
                  "harness": "bambu_a1", "serial": "039"}
    got = tested(None)
    check("a printer of another kind: the one it needs",
          got[0] == "bambu_a1", got)
    pg.unroute_all()
    print("The question about macros names the printer")
    text = pg.evaluate("""() => new Promise(done => Onboard.ask(
        {name: 'Voron', model: ''}, (title, html) => {
            done(html.replace(/<[^>]*>/g, '')); return false; }))""")
    check("one without a known model too",
          "add macros to Voron:" in text, text)
    print("Harnesses: the name isn't said twice")
    S.tab(pg, "hm-plugins")
    pg.wait_for_timeout(1500)
    twice = pg.evaluate("""() => [...document.querySelectorAll('.px-row')]
        .filter(r => r.querySelector('b') && [...r.querySelectorAll(
        '.px-hx-models')].some(m => m.textContent.trim()
        === r.querySelector('b').textContent.trim()))
        .map(r => r.querySelector('b').textContent)""")
    check("no such row", twice == [], twice)


ONE = (test_clock, test_no_help_on_page, test_public_topic, test_reset_red)
TWO = (test_harness_stays,)


def main():
    want = sys.argv[1] if len(sys.argv) > 1 else ""
    if want in "test_texts":
        test_texts()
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

        def clock(b, url, errors):
            b.playwright_ = p
            test_clock(b, url, errors)
        one = [clock if t is test_clock else t for t in ONE
               if want in t.__name__]
        S.run(one, p, [os.path.join(HERE, "serve_page.py"),
                       str(P.free_port())], True)
        S.run([t for t in TWO if want in t.__name__], p,
              [os.path.join(HERE, "test_settings_page.py"), "--standalone"],
              False)


if __name__ == "__main__":
    main()
    print(f"\n{P._passes} passed, {P._failures} failed")
    sys.exit(1 if P._failures else 0)
