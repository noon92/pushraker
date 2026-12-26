#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""In a real browser (as tests/test_import_page.py): Repeat, under
Maintenance due on Stock notifications. When it is sent again:
tests/test_maintenance.py.

  python3 tests/test_maintenance_page.py [folder for pictures]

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
DAYS, TIMES = "#nt-maint-days", "#nt-maint-times"
ROW = "#nt-rows tr[data-row=maintenance]"


def shot(pg, name):
    if Q.SHOTS:
        pg.locator(ROW).evaluate("n => n.scrollIntoView({block: 'center'})")
        settle(pg, 200)
        I.shot(pg, name)


def chosen(pg):
    """What the line says, as it is read."""
    return pg.evaluate("""([d, t]) => [d, t].map(i =>
        document.querySelector(i)).filter(s => s.offsetParent)
        .map(s => s.selectedOptions[0].textContent)""", [DAYS, TIMES])


def unsaved(pg):
    return pg.evaluate(
        "document.getElementById('pr-unsaved').offsetParent !== null")


def stored(pg):
    c = pg.evaluate(Q.CONFIG, "")
    return c["maintenance_repeat_days"], c["maintenance_repeat_times"]


def test_repeat(url, p):
    print("Maintenance due: Repeat")
    b = browser(p)
    try:
        for width in (1200, 390):
            pg = I.opened(b, url, width)
            I.tab(pg, "stock")
            check(f"at {width} px: never, and nothing else to choose",
                  chosen(pg) == ["never"], chosen(pg))
            shot(pg, f"maintenance-repeat-never-{width}")
            pg.select_option(DAYS, "2")
            settle(pg, 200)
            check("...every 2 days: until done, unless changed",
                  chosen(pg) == ["every 2 days", "until done"]
                  and unsaved(pg), chosen(pg))
            shot(pg, f"maintenance-repeat-until-done-{width}")
            pg.select_option(TIMES, "3")
            check("...3 times",
                  chosen(pg) == ["every 2 days", "3 times"])
            shot(pg, f"maintenance-repeat-3-times-{width}")
            apart, over = pg.evaluate("""([d, t]) => { const y = i =>
                document.querySelector(i).getBoundingClientRect().top;
                return [Math.abs(y(d) - y(t)),
                        document.documentElement.scrollWidth - innerWidth];
                }""", [DAYS, TIMES])
            check("...on one line, within the page", apart < 2
                  and over <= 0, (apart, over))
            pg.locator(f"{ROW} .nt-sub .nt-i").last.click()
            settle(pg, 300)
            shot(pg, f"maintenance-repeat-tooltip-{width}")
            check("no errors on the page", not pg.errors, pg.errors)
            pg.close()
        pg = I.opened(b, url, 1200)
        I.tab(pg, "stock")
        pg.select_option(DAYS, "1")
        pg.select_option(TIMES, "1")
        check("every day, once", chosen(pg) == ["every day", "once"])
        Q.save(pg)
        check("saved", stored(pg) == (1, 1) and not unsaved(pg), stored(pg))
        pg.reload()
        settle(pg, 2500)
        I.tab(pg, "stock")
        check("...and there when the page is opened again",
              chosen(pg) == ["every day", "once"], chosen(pg))
        pg.select_option(DAYS, "0")
        check("never again: the second list goes", chosen(pg) == ["never"])
        pg.close()

        # A number typed into the file that isn't one of the choices
        def typed(pg):
            def answer(route):
                r = route.fetch()
                d = r.json()
                d["result"].update(maintenance_repeat_days=10,
                                   maintenance_repeat_times=25)
                route.fulfill(response=r, json=d)
            pg.route(lambda u: "/server/pushraker/config" in u, answer)
        pg = I.opened(b, url, 1200, before=typed)
        I.tab(pg, "stock")
        check("another number, typed into the file: shown, nothing unsaved",
              chosen(pg) == ["every 10 days", "25 times"]
              and not unsaved(pg), chosen(pg))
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
            test_repeat(url, p)
    finally:
        srv.terminate()
        srv.wait(10)


if __name__ == "__main__":
    main()
    print(f"{P._passes} passed, {P._failures} failed")
    sys.exit(1 if P._failures else 0)
