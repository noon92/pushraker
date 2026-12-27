#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""In a real browser (as tests/test_import_page.py): a destination that was
turned off as a whole, on the printer's screen. The page says so, never
turns it on by itself, and has a way to.

  python3 tests/test_dest_off_page.py [--shots=folder]

Needs Playwright and a Chrome or Chromium; skipped, and said so, without
them."""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from pages import settle  # noqa: E402
import test_import_page as I  # noqa: E402

P, Q = I.P, I.Q
check, browser, opened, shot = I.check, I.browser, I.opened, I.shot
CONFIG = """async (off) => {
    const u = '/server/pushraker/config';
    const c = (await (await fetch(u)).json()).result;
    if (off) {
        c.destinations.forEach(d => { d.enabled = false; });
        await fetch(u, {method: 'POST', body: JSON.stringify(
            {enabled: false, destinations: c.destinations}),
            headers: {'Content-Type': 'application/json'}});
    }
    return c.destinations.map(d => d.enabled); }"""
# What the page shows of it: the red text above the buttons, the note on
# its tab, its line in the menu
SHOWN = """() => { const seen = i => { const n = document.getElementById(i);
        return n && n.offsetParent ? n.textContent.trim() : ''; };
    const b = document.querySelector('[data-dest]');
    return [seen('pr-dest-bad'), seen('ds-off-note'), b.title,
        getComputedStyle(b).getPropertyValue('--ds-line').trim(),
        seen('pr-unsaved') !== '']; }"""
OFF = "Turned off: nothing is sent to this destination"
BAD = "Destination Phone disabled, check configuration"


def test_off(url, p):
    print("A destination that was turned off as a whole")
    b = browser(p)
    try:
        pg = opened(b, url)
        Q.add_dest(pg, "ntfy", "Phone")
        pg.fill("#nt-server", "http://127.0.0.1:9")
        pg.fill("#dp-table input[data-chan-of]", "topic")
        Q.save(pg)
        got = pg.evaluate(SHOWN)
        check("on: nothing said", got[:2] == ["", ""] and OFF != got[2]
              and pg.evaluate(CONFIG, False) == [True], got)
        pg.evaluate(CONFIG, True)
        pg.reload()
        settle(pg, 2500)
        check("(it is off)", pg.evaluate(CONFIG, False) == [False])
        got = pg.evaluate(SHOWN)
        check("off: said in red above the buttons, its line in the menu red",
              got[0] == BAD and got[2] == OFF and got[3] == "#e5484d", got)
        pg.click("#pr-dest-bad a")
        settle(pg, 500)
        got = pg.evaluate(SHOWN)
        check("its tab says it, and opening it changes nothing",
              got[1] == OFF + " Turn on" and not got[4], got)
        shot(pg, "dest-off-1200")
        pg.set_viewport_size({"width": 390, "height": 844})
        settle(pg, 300)
        box = pg.evaluate("""(() => { const r = document.getElementById(
            'ds-turn-on').getBoundingClientRect();
            return [r.left, r.right]; })()""")
        check("...on a phone too, all of it", box[0] >= 0
              and box[1] <= 390, box)
        shot(pg, "dest-off-390")
        pg.set_viewport_size({"width": 1280, "height": 900})
        pg.click("#ds-turn-on")
        settle(pg, 400)
        got = pg.evaluate(SHOWN)
        check("Turn on: a change to save, nothing red any more",
              got[:2] == ["", ""] and got[2] != OFF and got[4]
              and pg.evaluate(CONFIG, False) == [False], got)
        Q.save(pg)
        check("...saved: it is on", pg.evaluate(CONFIG, False) == [True]
              and not pg.evaluate(SHOWN)[4])
    finally:
        b.close()


def test_one_recipient(url, p):
    print("One of several recipients can't be sent to")
    b = browser(p)
    try:
        pg = opened(b, url)
        Q.add_dest(pg, "email", "Mail")
        pg.select_option("#nt-email-preset", "other")
        for f, x in (("host", "mail.example.org"),
                     ("username", "me@example.org"), ("password", "pw"),
                     ("from", "me@example.org")):
            pg.fill("#nt-email-" + f, x)
        pg.fill("#dp-table input[data-chan-of]",
                "a@x.example, jürgen@x.example")
        Q.save(pg)
        settle(pg, 500)
        got = pg.evaluate(SHOWN)
        check("the text above the buttons names it, and doesn't say the "
              "destination is disabled", "jürgen@x.example" in got[0]
              and got[0].startswith("Mail: ") and "disabled" not in got[0]
              and got[3] != "#e5484d", got)
        shot(pg, "dest-one-recipient-1200")
        # (and the System notifications' own, filled in from the first)
        for f in pg.query_selector_all("#ds-form input"):
            if f.is_visible() and "jürgen" in f.input_value():
                f.fill("a@x.example")
        Q.save(pg)
        settle(pg, 500)
        check("put right: nothing said", pg.evaluate(SHOWN)[0] == "",
              pg.evaluate(SHOWN))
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
            test_off(url, p)
            test_one_recipient(url, p)
    finally:
        srv.terminate()
        srv.wait(10)


if __name__ == "__main__":
    main()
    print(f"{P._passes} passed, {P._failures} failed")
    sys.exit(1 if P._failures else 0)
