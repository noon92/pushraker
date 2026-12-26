#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""In a real browser (as tests/test_import_page.py): Print cost, on a
printer's General tab. The cost itself: tests/test_cost.py.

  python3 tests/test_cost_page.py [--shots=folder]

Needs Playwright and a Chrome or Chromium; skipped, and said so, without
them."""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from pages import settle  # noqa: E402
import test_import_page as I  # noqa: E402

P, Q, check, browser = I.P, I.Q, I.check, I.browser
KEYS = ("cost_currency", "cost_per_kg", "cost_watts",
        "cost_kwh")
NAMES, PRICES = "#co-list .co-name", "#co-list .co-price"


def stored(pg):
    c = pg.evaluate(Q.CONFIG, "")
    return [c[k] for k in KEYS]


def unsaved(pg):
    return pg.evaluate(
        "document.getElementById('pr-unsaved').offsetParent !== null")


def shot(pg, name):
    if Q.SHOTS:
        pg.locator("#co-sec").evaluate(
            "n => n.scrollIntoView({block: 'start'})")
        settle(pg, 200)
        I.shot(pg, name)


def filled(pg):
    pg.click("#co-open")
    pg.fill("#co-currency", "€")
    pg.locator(NAMES).first.fill("PLA")
    pg.locator(PRICES).first.fill("19,90")
    pg.click("#co-add")
    pg.locator(NAMES).nth(1).fill("PETG")
    pg.locator(PRICES).nth(1).fill("24.5")
    pg.fill("#co-other", "30")
    pg.fill("#co-watts", "120")
    pg.fill("#co-kwh", "0,35")


def test_page(url, p):
    print("Print cost")
    b = browser(p)
    try:
        for width in (1280, 360):
            pg = I.opened(b, url, width)
            I.tab(pg, "general")
            check(f"at {width} px: only the button",
                  pg.is_visible("#co-open") and not pg.is_visible("#co-body") and not unsaved(pg))
            shot(pg, f"cost-off-{width}")
            filled(pg)
            check("...pressed: everything else", pg.is_visible("#co-watts")
                  and unsaved(pg))
            shot(pg, f"cost-on-{width}")
            over = pg.evaluate("document.documentElement.scrollWidth"
                               " - innerWidth")
            check("...within the page", over <= 0, over)
            check("no errors on the page", not pg.errors, pg.errors)
            pg.close()
        pg = I.opened(b, url, 1280)
        I.tab(pg, "general")
        filled(pg)
        Q.save(pg)
        want = ["€", "PLA=19.9, PETG=24.5, other=30", "120", "0.35"]
        check("saved", stored(pg) == want and not unsaved(pg), stored(pg))
        pg.reload()
        settle(pg, 2500)
        I.tab(pg, "general")
        check("...and there when the page is opened again", pg.evaluate(
            "s => [...document.querySelectorAll(s)].map(i => i.value)",
            f"{NAMES}, {PRICES}") == ["PLA", "19.9", "PETG", "24.5", "30"]
            and not unsaved(pg))
        pg.locator("#co-list .nt-x").first.click()
        check("one taken off is a change", unsaved(pg))
        pg.locator(PRICES).first.fill("cheap")
        pg.click("#pr-save")
        pg.wait_for_timeout(500)
        check("not a price: nothing saved, its box outlined",
              stored(pg) == want and pg.locator(PRICES).first.evaluate(
                  "n => n.classList.contains('nt-live-bad')"), stored(pg))
        shot(pg, "cost-refused-1280")
        # (refused while another tab is open)
        pg.locator("#co-list .co-name").first.fill("PETG")
        pg.locator(PRICES).first.fill("dear")
        I.tab(pg, "stock")
        pg.click("#pr-save")
        settle(pg, 500)
        check("...from another tab: its tab opens, the box in view",
              pg.locator(PRICES).first.is_visible() and pg.evaluate(
                  "s => { const r = document.querySelector(s)"
                  ".getBoundingClientRect(); return r.top >= 0 && "
                  "r.bottom <= innerHeight; }", PRICES)
              and stored(pg) == want)
        check("no errors on the page", not pg.errors, pg.errors)
        pg.close()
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
            test_page(url, p)
    finally:
        srv.terminate()
        srv.wait(10)


if __name__ == "__main__":
    main()
    print(f"{P._passes} passed, {P._failures} failed")
    sys.exit(1 if P._failures else 0)
